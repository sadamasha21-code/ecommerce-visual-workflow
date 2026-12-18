"""Shared preflight and delivery invariants for the local studio."""
import hashlib
import json
import os
from pathlib import Path
import re
import unicodedata

from claim_checks import visible_text, scan_copy
from image_quality import pixel_digest
from commercial_checks import check_poster


def text_ok(text):
    return visible_text(text) and not scan_copy(text)['hard']


def key(text):
    return ' '.join(unicodedata.normalize('NFKC',text).casefold().split())


def reviewer_ok(name):
    return text_ok(name) and not re.fullmatch(
        r'(?:todo|tbd|fixme|tbc|none|null|n/?a|unknown|pending|reviewer|待填(?:写)?|待确认|待审核|未填(?:写)?|未指定|请填写|测试占位|[-_?.…]+)[ .!。]*',
        key(name).replace(' ','').replace('\u200b',''))


def license_issue(asset):
    """Explicit exclusions are binding. Missing/free-text rights still require human review."""
    negative=r'(?i)\b(?:internal|archive|editorial|personal|evaluation|research|demo)[ -]only\b|internal (?:archive|use)|\bno (?:external|commercial|production)|not (?:cleared|permitted|licensed|authorized|allowed)|non[ -]?commercial|\b(?:expired|revoked|denied|forbidden|restricted)\b|仅(?:限|供)?(?:内部|归档|演示|研究|学习|试用)|禁(?:止)?(?:商用|外传|上传|对外)|不得(?:商用|发布|上传|对外)|未授权|不可商用|无商用授权|已过期|已撤销'
    negative+=r'|not for (?:any )?(?:commercial|external|production)|(?:commercial|external) use (?:is )?(?:prohibited|not allowed)|internal (?:review|distribution) only|(?:不得|禁止|不可|不能)(?:用于|进行)?(?:商业|商用|对外|上传|发布)|仅(?:限|供)?(?:本)?(?:公司|团队|组织)内部|禁止用于生产|仅供审阅'
    for field in ('license_scope','license','usage'):
        value=asset.get(field)
        if value in (None,''):
            continue
        if isinstance(value,dict):
            if any(k in value and value[k] is not True for k in ('production','commercial','external','upload')):
                return field
            value=json.dumps(value,ensure_ascii=False)
        if not isinstance(value,str):
            return field
        statement=re.sub(r'\b(?:not restricted|no restrictions?(?: on commercial use)?)\b',' ',key(value))
        if re.search(negative,statement):
            return field
    return None


def cover_issue(target,frame):
    if frame['slot']!='content_cover' or target['platform']!='tmall':
        return None
    if frame.get('content_entry',target.get('content_entry'))!='live_preview':
        return '天猫封面请明确指定直播预告入口 content_entry=live_preview，其他入口待核。'
    if frame.get('cover_format',target.get('cover_format')) not in ('portrait','landscape'):
        return '天猫直播预告请明确指定 cover_format 为 portrait 或 landscape。'
    return None


def complete_covers(target):
    if target.get('complete_live_set') is not True:
        return
    frames=[f for f in target['images'] if isinstance(f,dict) and f.get('slot')=='content_cover']
    directions=[f.get('cover_format',target.get('cover_format')) for f in frames]
    if (target['platform']!='tmall' or target['market']!='CN' or len(frames)!=2
            or any(cover_issue(target,f) for f in frames)
            or set(directions)!={'portrait','landscape'}):
        raise ValueError('成套横竖封面须在同一天猫 CN 目标明确指定直播预告横版、竖版各一张。')


_REQUIRED_VALUE={
    'packaging_contents':'packaging_components','component_diagram':'component_list',
    'feature_evidence':'feature_list','usage_instructions':'usage_steps',
    'matched_comparison_evidence':'data_points','actual_store_assets':'business_description'
}
_EXTRA_TEXT=re.compile(
    r'\b(?:add|write|include|print|overlay|display|render|show|insert|put|place|draw)\s+(?:(?:the|a|an|visible|bold|large|red|promo|promotional)\s+)*(?:words?|text|captions?|headlines?|slogans?|lettering|labels?|title|copy|typography)\b|'
    r'\b(?:add|write|print|overlay|display|render|show|insert|place)\s+["“\x27]|'
    r'\b(?:text|headline|caption|slogan)\s*[:=]|(?:添加|印上|写上|写入|加上|叠加|显示|加入|标注|放置|印刷|加印).{0,12}(?:文字|标语|标题|字幕|字样|文案|[“「"])|'
    r'(?:текст|надпись)\s*[:«"]|(?:добавить|напиши|добавь)\s+(?:текст|надпись)|(?:text|schriftzug)\s+(?:einfügen|hinzufügen|drucken)')
def extra_text(value,labels):
    if not isinstance(value,str):
        return False
    statement=key(value)
    statement=re.sub(r'\b(?:do not|never|don.t|must not|without)\s+(?:add|print|write|overlay|include|display|adding|printing)\b|(?:不得|不要|不|禁止|勿)(?:添加|印上|写上|加入|加上|叠加|显示|放置)','',statement)
    if not _EXTRA_TEXT.search(statement):
        return False
    quoted=re.findall(r'["“「«\x27]([^"”」»\x27]+)["”」»\x27]',statement)
    return not quoted or any(q not in {key(v) for v in labels if isinstance(v,str)} for q in quoted)


def creative_issue(case,frame,proof,chosen,stage,locale=None,style=''):
    """Check structural evidence before producing a runnable prompt."""
    ident=case['id']
    values=frame.get('variables',{})
    if not isinstance(values,dict):
        raise ValueError('图位 variables 需要对象。')
    labels=frame.get('image_text',[])
    if not isinstance(labels,list):
        raise ValueError('图内文字须为数组。')
    if any(extra_text(v,labels) for v in [style,*values.values()]):
        return '额外加字指令与 image_text 不一致，请将要印的文字只填入逐图文字清单。'
    for requirement in case['requirements']:
        if requirement in ('product_reference','product_identity','package_or_variant_manifest'):
            continue
        row=proof[requirement]
        expected={'packaging_contents':'contents','measured_dimensions':'dimensions'}.get(requirement,requirement)
        if row.get('topic')!=expected:
            return f'{requirement} 需要 {expected} 主题的同款证据。'
        field=_REQUIRED_VALUE.get(requirement)
        if field and text_ok(values.get(field)) and key(values[field])!=key(row['value']):
            return f'{field} 须与 {requirement} 的已确认内容一致。'
        if requirement in ('actual_screen_assets','garment_inside_reference','actual_store_assets'):
            refs=row.get('asset_ids')
            if refs is not None and (not isinstance(refs,list) or not refs or
                    any(ref not in {a['asset_id'] for a in chosen} for ref in refs)):
                return f'{requirement} 引用的原照不在当前图位。'
    if ident=='multi-angle-grid':
        row=proof['distinct_angle_photos']
        if row.get('topic')!='distinct_angle_photos':
            return '多角度证据主题不符。'
        grid=frame.get('grid_size',2)
        if type(grid) is not int or grid not in (2,3):
            return 'grid_size 仅支持 2 或 3。'
        independent={pixel_digest(stage/a['snapshot']) for a in chosen}
        if len(independent)!=len(chosen):
            return '多角度图含重复照片，请逐张选择不同视角。'
        if len(independent)<grid*grid:
            return f'{grid}×{grid} 多角度图必须提供至少 {grid*grid} 张独立像素的同款照片。'
    if ident=='multi-product':
        row=proof['package_or_variant_manifest']
        if row.get('topic') not in ('package_or_variant_manifest','contents'):
            return '套装须提供同 SKU 的清单证据，不能以其他事实替代。'
        value=values.get('product_set_description')
        if text_ok(value) and key(value)!=key(row['value']):
            return '商品组合与套装清单不一致，请使用已核清单的原文。'
    if ident=='poster-banner':
        row=proof['promotion_terms']
        if row.get('topic')!='promotion_terms':
            return '促销证据主题不符。'
        fields=['headline_text','subtitle_text','price_info','cta_text']
        lines=[values.get(k) for k in fields]
        if all(map(text_ok,lines)):
            if labels!=lines:
                return '海报标题、副题、价格及行动语须按序与逐图 image_text 完全一致。'
            try:
                check_poster(lines,row,locale)
            except ValueError as exc:
                return str(exc)
    return None


def live_input_hash(run,copy_path,review_path):
    frozen=(run/'delivery').resolve()
    parts=[]
    for path in (copy_path,review_path):
        actual=path.resolve()
        if frozen==actual or frozen in actual.parents:
            raise ValueError('归档副本不能作为当前终稿或复核表，请使用原工作文件。')
        try:
            label=os.path.relpath(actual,run.resolve())
        except ValueError:
            label=str(actual)
        parts.append(os.path.normcase(label))
    if parts[0]==parts[1]:
        raise ValueError('终稿与审核表必须独立。')
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False).encode('utf8')).hexdigest()


def dispatch_binding(task,record,event,input_hash,request_id=None,reason=None):
    if event is None:
        if request_id or reason:
            raise ValueError('该图位没有可关联的派发记录。')
        return {}
    if (not isinstance(event,dict) or event.get('task')!=task['id']
            or event.get('plan_sha256')!=record['sha256'] or not text_ok(event.get('request_id'))
            or event.get('source_ids')!=task['source_ids']
            or event.get('state') not in ('awaiting_receive','received','unknown','submitted')):
        raise ValueError('派发记录与当前任务不一致。')
    expected=event['request_id']
    if request_id is not None and request_id!=expected:
        raise ValueError('回传请求编号不一致。')
    outputs=[x['sha256'] for x in event.get('outputs',[])]
    changed=input_hash not in outputs
    if changed and not (request_id==expected and text_ok(reason)):
        raise ValueError('当前回传与通道输出不符。核实原请求后，显式提供 --request-id 和 --replacement-reason 记录修图或人工替换。')
    if event.get('state')=='received' and event.get('received_sha256')!=input_hash:
        raise ValueError('该派发已接收不同母版，请另建修订。')
    return dict(request_id=expected,channel=event['channel'],dispatch_outputs=outputs,
                replacement_reason=reason if changed else None)


def check_ocr(item,required,task_id):
    # Machine transcription is fallible. Record a separate human verdict for each issue.
    if item.get('ocr')!=required:
        raise ValueError(task_id+' OCR 核对记录已变更，请用原转录重新生成审核表。')
    issues=set(required.get('issues',[]))-{'missing_ocr'}
    decisions=item.get('ocr_resolution',{})
    if not isinstance(decisions,dict) or set(decisions)!=issues:
        raise ValueError(task_id+' 需要分别裁定 OCR 疑点。')
    for issue in issues:
        row=decisions[issue]
        if not (isinstance(row,dict) and row.get('decision')=='verified_on_image' and text_ok(row.get('reason'))):
            raise ValueError(task_id+' 请逐项看图，记录 OCR 误识别依据。实际错字须退回修订。')
        zone='original' if issue=='original_mismatch' else 'overlay'
        expected=required.get('expected_original',[]) if zone=='original' else required['expected']
        if row.get('observed')!=expected:
            raise ValueError(task_id+' 人工逐字转录与预期不符，请修订原图。')
        if issue=='low_or_unknown_confidence' and row.get('observed_original')!=required.get('expected_original',[]):
            raise ValueError(task_id+' 低置信度时须同时核对原始标签。')
