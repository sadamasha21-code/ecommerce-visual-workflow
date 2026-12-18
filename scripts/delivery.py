"""Build a SKU-bound image, localized copy and platform-specification delivery."""
import argparse
import time
import uuid
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'visual_batch'))
from composition_engine import CONFIG, rule_for
from intake import read, sha, write
from production import exclusive
from product_data import load_products, select_product
from localized_copy import prepare_copy, validate_copy, FIELDS
from composition_engine import normalize_category, versions
from claim_checks import check_claims, validate_evidence, scan_copy, visible_text
from image_quality import pixel_digest, inspect_image
from placement_v15 import (local_case, assign_panels, compose_photos, preflight,
                            crop_return, fill_template, resolved)

from claim_checks import scope_evidence
from commercial_checks import check_offer
from delivery_rules import (reviewer_ok, license_issue, cover_issue, complete_covers, creative_issue,
                            live_input_hash, dispatch_binding, check_ocr)

CASES = ROOT / 'references' / 'creative-cases'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode('utf8')).hexdigest()


def snapshot(run):
    plan = read(run / 'plan.json')
    if not isinstance(plan, dict) or plan.get('version') != '1.7.0':
        raise ValueError('旧任务只读。请用原始输入在新目录重新 plan 并复核。')
    signature = plan.pop('sha256')
    if digest(plan) != signature:
        raise ValueError('任务内容已更改，请重新 plan。')
    plan['sha256'] = signature
    for asset in plan['product']['assets']:
        if asset.get('snapshot') and sha(run / asset['snapshot']) != asset['sha256']:
            raise ValueError('冻结的商品素材已变化。')
    return plan


def specification(target, category):
    category = normalize_category(category)
    index = read(ROOT / 'references/market-research/index.json')
    group = index['categories'].get(category, {}).get('group', read(CONFIG / 'extra-groups.json').get(category))
    if not group:
        raise ValueError('品类尚未核实，请使用目录编号或配置该品类。')
    rule, sources, note = rule_for(dict(target, category=category), group)
    registry = read(CONFIG / 'sources.json')
    result = dict(rule=rule, sources=[registry[key] for key in sources], note=note, upload_rules=[])
    platform = read(CONFIG / 'platforms' / (target['platform'] + '.json'))
    result['gallery_set'] = platform.get('gallery_set', {})
    if not rule or rule.get('mode') == 'hold':
        return result
    canvas = read(CONFIG / 'canvas.json')
    result['size'] = rule.get('size', canvas.get(target['platform'], canvas['default']))
    result['size_basis'] = '工作室输出尺寸；已核上传限制另列 file_check 与 upload_rules'
    result['file_check'] = rule.get('file_check', {})
    result['proof'] = rule.get('proof', dict(grade='旁证', gap=note))
    # Existing upload limits apply only to the same market and product gallery.
    if target['slot'] in ('hero', 'gallery'):
        for file in (ROOT / 'platforms' / target['platform']).glob('*规则*.md'):
            match = re.search(r'```json\s*(.*?)```', file.read_text('utf8'), re.S)
            if not match:
                continue
            profile = json.loads(match[1])
            if profile['market'] == target['market']:
                result['upload_rules'] = profile['rules']
                result['upload_sources'] = profile['sources']
    return result


def choose_case(request, rule, cases):
    local = local_case(request, rule)
    if local:
        cases = [*cases,local]
    eligible = [c for c in cases if request['slot'] in c['slots']
                and (set(c['composition_ids']) & set(rule['allowed']) or c['id'] in rule.get('creative_cases',[]))
                and (not c['has_text'] or rule.get('captions') or rule.get('headline'))]
    # A four-line promotional design cannot satisfy a headline-only placement.
    if not rule.get('captions'):
        eligible=[c for c in eligible if c['id']!='poster-banner']
    if request.get('case'):
        selected = next((c for c in cases if c['id'] == request['case']), None)
        if selected is None and request['case'] in ('verified-label','live-portrait','live-landscape'):
            return None,'原照模板与发布入口不符。'
        if selected is None:
            raise ValueError('未知案例 ' + request['case'])
        if selected not in eligible:
            return None, '该案例与当前图位构图配置不匹配。'
        return selected, None
    if not eligible:
        return None, '当前图位缺少兼容的案例。'
    preferred = 'hero-image' if request['slot'] == 'hero' else 'detail-macro'
    return next((c for c in eligible if c['id'] == preferred), eligible[0]), None


def prompt_for(case, product, target, spec, request, style, evidence):
    if not isinstance(request.get('variables',{}),dict):
        raise ValueError('图位 variables 需要对象。')
    values = dict(request.get('variables', {}))
    scoped = dict(select_product(product, target['platform'], target['locale'])['fields'])
    name = scoped.get('name') or scoped.get('title') or product.get('name')
    # A frame may not silently override the scoped product identity.
    if any(k in values and values[k]!=name for k in ('product','product_description')):
        return '', [k for k in ('product','product_description') if k in values and values[k]!=name]
    values.update(product_description=name,product=name)
    labels = request.get('image_text', [])
    rule=spec['rule']
    if not isinstance(labels,list) or not all(isinstance(label,str) for label in labels):
        raise ValueError('图内文字必须为字符串数组。')
    if (labels and not (rule.get('captions') or rule.get('headline'))) or (
            labels and not rule.get('captions') and len(labels)>1):
        raise ValueError('该图位禁新增文字或仅允许一个标题。')
    if (any(row['severity']=='error' for row in validate_copy({'image_text':labels},target['locale']))
            or not all(resolved(v) for v in labels)):
        raise ValueError('图内文案类型、占位或语言检查失败。')
    for line in labels:
        check_claims(line,evidence,product['sku'],field='image_text',locale=target['locale'])
    check_offer(' '.join(labels),evidence,locale=target['locale'])
    if case.get('roles'):
        return case['instruction'], [] if visible_text(name) else ['product_identity']
    template = read(CASES / case['prompt_path'])['prompt_template']
    filled,unresolved=fill_template(template,values)
    if not visible_text(name):
        unresolved.add('product_identity')
    for k in case['variable_names']:
        if k not in unresolved:
            if case['id']!='poster-banner' or k not in ('headline_text','subtitle_text','price_info','cta_text'):
                check_offer(values[k],evidence,locale=target['locale'])
            check_claims(values[k],evidence,product['sku'],field=k,locale=target['locale'])
    if case['id']=='multi-angle-grid':
        side=request.get('grid_size',2)
        filled['grid']=f'{side}x{side} equal squares'
        filled['variation']='Use only the supplied independent source views of this SKU. No new colorways.'
    text=json.dumps(filled, ensure_ascii=False)
    # Examples in proof are for reviewers. Only scoped constraints reach the model.
    spec_text = json.dumps(dict(size=spec['size'], facts=rule.get('facts', []),
                               captions=rule.get('captions', False), headline=rule.get('headline',False)),
                           ensure_ascii=False)
    scoped={k:v for k,v in scoped.items() if k in ('sku','name','brand','style','model','color','visible_features','locked_features')}
    scoped['sku']=product['sku']
    for k in ('locked_features','confirmed','demo_only'):
        if k in product:
            scoped[k]=product[k]
    if not resolved(style):
        raise ValueError('套图风格为空或含占位。')
    check_offer(style,evidence,locale=target['locale'])
    check_claims(style,evidence,product['sku'],field='campaign_style',locale=target['locale'])
    def verify_fields(value,field):
        if isinstance(value,dict):
            for k,v in value.items():
                verify_fields(v,field+'.'+k)
        elif isinstance(value,list):
            for v in value:
                verify_fields(v,field)
        elif isinstance(value,str):
            check_offer(value,evidence,locale=target['locale'])
            check_claims(value,evidence,product['sku'],field=field,locale=target['locale'])
    for k in ('style','color','visible_features','locked_features','confirmed'):
        verify_fields(scoped.get(k),k)
    prompt = '\n'.join([
        'Create one image of the exact SKU in the attached reference assets. Preserve its shape, color, construction and branding.',
        'Campaign style: ' + style,
        'Creative structure: ' + text,
        'SKU data to check against reference photos: ' + json.dumps(scoped, ensure_ascii=False),
        'Unknowns to exclude from visual claims: ' + json.dumps(product.get('unknown',[]),ensure_ascii=False),
        'Protect subject and all labels inside center 5:8 safe area when generating on 2:3 canvas.' if request.get('safe_center_crop') else '',
        'Claim evidence supplied for this SKU: ' + json.dumps(evidence, ensure_ascii=False),
        'Placement and final export requirements override all template defaults: ' + spec_text,
        'Use no additional performance, materials, accessories or certifications beyond the supplied evidence.',
        'Render only these exact local-language labels, then visually check typography: ' + json.dumps(labels,ensure_ascii=False)
        if labels else 'Use no additional readable text or placeholder text. Preserve existing genuine product branding.',
        'Target ' + target['platform'] + ' ' + target['market'] + '. Export one independent frame.'
    ])
    return prompt, sorted(unresolved)


def plan(args):
    products = load_products(args.product)
    selected = [p for p in products if p['sku'] == args.sku]
    if len(selected) != 1:
        raise ValueError('SKU 必须在输入中唯一匹配。')
    product = selected[0]
    request = read(args.request)
    if not isinstance(request,dict) or not isinstance(request.get('targets'),list):
        raise ValueError('请求应为含 targets 数组的对象。')
    category = normalize_category(request.get('category',product.get('category')))
    if product.get('category') and normalize_category(product['category']) != category:
        raise ValueError('请求品类与商品资料冲突，请先核对本款商品卡。')
    product['category']=category
    targets = request['targets']
    if not targets:
        raise ValueError('至少指定一个目标站点。')
    evidence=validate_evidence(request.get('evidence',{}),product['sku'])
    request['evidence']=evidence
    if args.run.exists():
        raise ValueError('请选择新的任务目录。')
    args.run.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.run.parent) as tmp:
        stage = Path(tmp) / 'job'
        stage.mkdir()
        for i, asset in enumerate(product['assets']):
            if asset.get('sku') != product['sku']:
                raise ValueError('资产所属 SKU 不一致。')
            path = Path(asset.get('file', ''))
            asset.pop('snapshot',None)
            if asset.get('status')!='local_verified' or not path.is_file():
                continue
            checksum = sha(path)
            if asset.get('sha256') and asset['sha256'] != checksum:
                raise ValueError('产品资产摘要与文件不一致。')
            dest = Path('assets') / (str(i) + path.suffix.lower())
            (stage / dest).parent.mkdir(exist_ok=True)
            shutil.copyfile(path, stage / dest)
            asset.update(snapshot=dest.as_posix(), sha256=checksum)
        cases = read(CASES / 'index.json')['cases']
        rows, copies, scoped_ledgers = [], {}, {}
        locales = read(CONFIG / 'locales.json')
        style = request.get('style', 'Consistent neutral studio light, realistic surface texture, stable product identity.')
        for index, target in enumerate(targets, 1):
            if not isinstance(target,dict) or not isinstance(target.get('images'),list) or not target.get('images'):
                raise ValueError('每个目标至少指定一个图位。')
            locale = locales.get(target['market'], [None])[0]
            if not locale or target.get('locale',locale).replace('_','-')!=locale:
                raise ValueError('目标市场缺少语言配置。')
            target['locale'] = locale
            target_id = f'target-{index:02}'
            applicable=scope_evidence(evidence,target['platform'],locale,target['market'])
            copies[target_id] = prepare_copy(product, locale, target['platform'], market=target['market'],evidence=applicable)
            applicable=validate_evidence(copies[target_id]['claim_sources'],product['sku'])
            scoped_ledgers[target_id]=applicable
            if type(target.get('complete_live_set',False)) is not bool:
                raise ValueError('complete_live_set 必须为布尔值。')
            complete_covers(target)
            migrate_image_text(target,category,copies[target_id]['copy'])
            text_by_task={}
            for number, frame in enumerate(target['images'], 1):
                task_id = f'{target_id}-{number:02}'
                if not isinstance(frame,dict) or type(frame.get('safe_center_crop',False)) is not bool:
                    raise ValueError('图位需对象，safe_center_crop 需布尔值。')
                text_by_task[task_id]=frame.get('image_text',[])
                placement = dict(target, slot=frame['slot'])
                placement.update({k: frame[k] for k in ('content_entry', 'cover_format') if k in frame})
                spec = specification(placement, category)
                task = dict(id=task_id, target=target_id, sku=product['sku'], category=category,
                            platform=target['platform'], market=target['market'], locale=locale,
                            slot=frame['slot'], specification=spec, state='held', source_assets=[],
                            image_text=text_by_task[task_id],safe_center_crop=frame.get('safe_center_crop',False),
                            generation_channel=request.get('generation_channel', 'host'))
                rows.append(task)
                entry_problem=cover_issue(target,frame)
                if entry_problem:
                    task['reason']=entry_problem
                    continue
                if not spec['rule'] or spec['rule'].get('mode') == 'hold':
                    task['reason'] = '发布入口仍待核。' + spec['note']
                    continue
                case, problem = choose_case(frame, spec['rule'], cases)
                if problem:
                    task['reason'] = problem
                    continue
                task.update(case=case['id'], case_requirements=case['requirements'])
                missing_evidence = [key for key in case['requirements'] if key not in ('product_identity','product_reference')
                                    and not applicable.get(key)]
                if missing_evidence:
                    task['reason'] = '案例需要本款证据 ' + ', '.join(missing_evidence)
                    continue
                # Reference selection is explicit where supplied, otherwise scoped assets of this SKU.
                assets=product['assets']
                if 'asset_ids' in frame and 'assets' in frame:
                    raise ValueError('资产编号与资产 ID 只能指定一种。')
                if 'asset_ids' in frame:
                    ids=frame['asset_ids']
                    by_id={a['asset_id']:i for i,a in enumerate(assets)}
                    if not isinstance(ids,list) or not ids or any(k not in by_id for k in ids):
                        raise ValueError('指定的资产 ID 不存在。')
                    indices=[by_id[k] for k in ids]
                else:
                    indices=frame.get('assets',list(range(len(assets))))
                if not isinstance(indices,list) or any(type(i) is not int or not 0<=i<len(assets) for i in indices):
                    raise ValueError('参考资产编号越界或类型错误。')
                chosen=[]
                excluded=[i for i in indices if license_issue(assets[i])]
                if excluded:
                    task['rights_exclusions']=excluded
                for i in indices:
                    if i in excluded:
                        continue
                    asset=assets[i]
                    if (asset.get('locale') not in (None,'',locale)
                        or asset.get('channel') not in (None,'',target['platform'])
                        or asset.get('market') not in (None,'',target['market'])
                        or not asset.get('snapshot')):
                        continue
                    try:
                        with Image.open(stage/asset['snapshot']) as photo:
                            photo.load()
                    except (ValueError,OSError):
                        continue
                    chosen.append(asset)
                if ('assets' in frame or 'asset_ids' in frame) and len(chosen)!=len(indices):
                    task['reason']='指定原照有禁止使用的授权说明。' if excluded else '指定原照缺失、不可解码或不适用于目标范围。'
                    task['unavailable']=[i for i in indices if assets[i] not in chosen]
                    continue
                if not chosen and excluded:
                    task['reason']='无可用原照，请核对素材使用授权。'
                    continue
                problem=creative_issue(case,frame,applicable,chosen,stage,locale,style)
                if problem:
                    task['reason']=problem
                    continue
                if case.get('roles'):
                    chosen,problem=assign_panels(case,chosen)
                    if problem:
                        task['reason']=problem
                        continue
                    code=case['composition_ids'][0]
                    task['panels']=next(c['panels'] for c in versions() if c['id']==code)
                    task['generation_channel']='local_photos'
                task['source_assets']=[a['snapshot'] for a in chosen]
                task['source_ids']=[a['asset_id'] for a in chosen]
                prompt, missing = prompt_for(case, product, target, spec, frame, style, applicable)
                task.update(prompt=prompt, missing_variables=missing)
                if missing or not task['source_assets']:
                    task['reason'] = '补齐提示词变量或当前款色的本地原照。'
                    continue
                task['state'] = 'awaiting_image'
                (stage / 'prompts').mkdir(exist_ok=True)
                (stage / 'prompts' / (task_id + '.txt')).write_text(prompt, encoding='utf8')
            if any(text_by_task.values()) or 'image_text' in copies[target_id]['copy']:
                labels=[s for lines in text_by_task.values() if isinstance(lines,list) for s in lines]
                copies[target_id]=prepare_copy(product,locale,target['platform'],market=target['market'],
                                               evidence=applicable,image_text_override=labels)
            copies[target_id]['image_text_by_task']=text_by_task
        record = dict(version='1.7.0',run_id=uuid.uuid4().hex, product=product, category=category, targets=targets, tasks=rows,
                      style=style, copies=copies, input_sha256=sha(args.product), request_sha256=sha(args.request))
        record['evidence'] = {key:item for key,item in evidence.items()
                              if any(key in scope_evidence({key:item},t['platform'],t['locale'],t['market']) for t in targets)}
        record['evidence_by_target']=scoped_ledgers
        record['sha256'] = digest(record)
        write(stage / 'plan.json', record)
        write(stage/'review-head.json',dict(plan_sha256=record['sha256'],review_id=None,ocr_sha256=None))
        write(stage / 'copy-draft.json', {key: value['copy'] for key,value in copies.items()})
        write(stage / 'review-template.json', review_template(record))
        stage.rename(args.run)
    print(args.run / 'plan.json')


def find_task(record, task_id):
    task = next((task for task in record['tasks'] if task['id'] == task_id), None)
    if not task or task['state'] != 'awaiting_image':
        raise ValueError('该图位尚未进入生图阶段。')
    return task


def file_checks(path, spec, slot):
    with Image.open(path) as im:
        width, height = im.size
        fmt = im.format
    if [width, height] != spec['size'] or fmt != 'JPEG':
        raise ValueError('最终尺寸或格式与任务不符。')
    check = spec.get('file_check', {})
    if check:
        a,b = check['aspect']
        if width*b != height*a or min(width,height) < check['min_side'] or path.stat().st_size > check['max_bytes']:
            raise ValueError('输出未达到该图位文件限制。')
    for rule in spec['upload_rules']:
        if rule.get('status') != 'verified' or rule.get('level') != 'required' or rule['scope'] not in (slot,'gallery'):
            continue
        values = {'min_long_edge': max(width,height), 'max_long_edge': max(width,height),
                  'min_width': width, 'min_height': height, 'max_bytes': path.stat().st_size}
        key = rule['key']
        if key == 'min_size' and (width < rule['value'][0] or height < rule['value'][1]):
            raise ValueError('输出未达到最小宽高。')
        if key == 'aspect_ratio' and width*rule['value'][1] != height*rule['value'][0]:
            raise ValueError('输出未符合已核宽高比。')
        if key == 'formats' and fmt not in rule['value']:
            raise ValueError('输出格式未获当前图位支持。')
        if key in values and ((key.startswith('min_') and values[key] < rule['value']) or
                              (key.startswith('max_') and values[key] > rule['value'])):
            raise ValueError('输出未通过 ' + rule['id'])



def binding(record, task):
    return dict(task=task['id'], target=task['target'], sku=task['sku'], slot=task['slot'],
                plan_sha256=record['sha256'], task_sha256=digest(task),
                file='images/'+task['id']+'.jpg',size=task['specification']['size'])


def dispatch_event(run,task_id):
    ledger=run/'dispatch'/(task_id+'.json')
    trace=run/'request-ids'/(task_id+'.json')
    if not ledger.exists() and not trace.exists():
        return None
    if not ledger.is_file() or not trace.is_file():
        raise ValueError('派发记录不完整，请核对原始请求，勿重复派发。')
    event=read(ledger)
    if not isinstance(event,dict) or read(trace)!={'request_id':event.get('request_id')}:
        raise ValueError('派发记录的请求编号已变化。')
    return event


def check_prompt(run,task):
    path=run/'prompts'/(task['id']+'.txt')
    if not path.is_file() or path.read_text('utf8')!=task['prompt']:
        raise ValueError(task['id']+' 提示词丢失或已更改，请恢复冻结版本或重新 plan。')
    return path


def verify_channel(event,engine):
    if not event:
        return
    declared={'apiz':'apiz','dreamina':'dreamina','dreamina-canvas':'dreamina','local_photos':'local_photos'}.get(engine.strip().casefold())
    if declared and declared!=event['channel']:
        raise ValueError('回传工具与原派发通道冲突，请核对原请求及修图记录。')


def receipt_for(run, record, task, image):
    check_prompt(run,task)
    ref=run/'receipts'/(task['id']+'.json')
    if not ref.is_file() or not image.is_file():
        raise ValueError(task['id']+' 缺成图或回执，请补交。')
    row=read(ref)
    if not isinstance(row,dict) or any(row.get(k)!=v for k,v in binding(record,task).items()):
        raise ValueError(task['id']+' 回执串位或已过期。')
    if (row['sha256']!=sha(image) or row['bytes']!=image.stat().st_size or
            not visible_text(row.get('engine')) or row['pixel_sha256']!=pixel_digest(image)):
        raise ValueError(task['id']+' 输出内容与回执不符。')
    raw=run/'originals'/(task['id']+'.bin')
    if not raw.is_file() or sha(raw)!=row['input_sha256']:
        raise ValueError(task['id']+' 回传母版与回执不符。')
    event=dispatch_event(run,task['id'])
    verify_channel(event,row['engine'])
    if event is not None or 'request_id' in row:
        provenance=dispatch_binding(task,record,event,row['input_sha256'],row.get('request_id'),row.get('replacement_reason'))
        if (not event or event.get('state')!='received' or event.get('received_sha256')!=row['input_sha256']
                or event.get('received_engine')!=row['engine']
                or event.get('replacement_reason')!=row.get('replacement_reason')
                or any(row.get(k)!=v for k,v in provenance.items())):
            raise ValueError('回执与通道派发记录不一致。')
    file_checks(image,task['specification'],task['slot'])
    return row


def receive(args):
    with exclusive(args.run):
        return accept(args)


def accept(args):
    record=snapshot(args.run)
    task=find_task(record,args.task)
    check_prompt(args.run,task)
    if not visible_text(args.engine):
        raise ValueError('请记录实际作图工具。')
    dest=args.run/'images'/(args.task+'.jpg')
    receipt=args.run/'receipts'/(args.task+'.json')
    raw=args.run/'originals'/(args.task+'.bin')
    input_hash=sha(args.image)
    ledger=args.run/'dispatch'/(args.task+'.json')
    event=dispatch_event(args.run,args.task)
    verify_channel(event,args.engine)
    prior=read(receipt) if receipt.is_file() else {}
    provenance=dispatch_binding(task,record,event,input_hash,
        getattr(args,'request_id',None) or prior.get('request_id'),
        getattr(args,'replacement_reason',None) or prior.get('replacement_reason'))
    def confirm_received():
        if event and event['state']!='received':
            event.update(state='received',received_sha256=input_hash,received_engine=args.engine,
                         replacement_reason=provenance['replacement_reason'],
                         received_at=datetime.now(timezone.utc).isoformat())
            write(ledger,event)
    if receipt.exists():
        row=read(receipt)
        if row.get('input_sha256')!=input_hash or row.get('engine')!=args.engine:
            raise ValueError('已有不同的图位回传，请另建修订。')
        if any(row.get(k)!=v for k,v in provenance.items()) or (not event and 'request_id' in row):
            raise ValueError('该回执的派发记录不符。')
        if dest.exists():
            confirm_received()
            receipt_for(args.run,record,task,dest)
            print(dest)
            return
        if any(row.get(k)!=v for k,v in binding(record,task).items()):
            raise ValueError('原始回执不属于该任务。')
    dest.parent.mkdir(exist_ok=True)
    raw.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.run) as tmp:
        incoming=Path(tmp)/'input'
        shutil.copyfile(args.image,incoming)
        if sha(incoming)!=input_hash:
            raise ValueError('读取时文件发生变化。')
        if task.get('panels'):
            expected=Path(tmp)/'expected.png'
            compose_photos(args.run,task,expected)
            if pixel_digest(incoming)!=pixel_digest(expected):
                raise ValueError('本图位限已冻结的原照排版，请用 dispatch --execute 本地制作。')
        normalized=Path(tmp)/'image.jpg'
        with Image.open(incoming) as src:
            if getattr(src,'n_frames',1)!=1:
                raise ValueError('请上传单帧成图。')
            im=ImageOps.exif_transpose(src)
            initial=list(im.size)
            im,box=crop_return(im,task)
            layout=binding(record,task)
            quality=inspect_image(im,layout['size'],aspect_tolerance=.01)
            from photo_io import photo_rgb
            rgb=photo_rgb(im)
            rgb=ImageOps.fit(rgb,tuple(layout['size']),method=Image.Resampling.LANCZOS)
            rgb.save(normalized,quality=94,subsampling=0)
        file_checks(normalized,task['specification'],task['slot'])
        data=dict(**layout,**provenance,input_sha256=input_hash,original_size=initial,crop=box,quality=quality,
                  engine=args.engine,sha256=sha(normalized),pixel_sha256=pixel_digest(normalized),
                  bytes=normalized.stat().st_size)
        if receipt.exists() and row!=data:
            raise ValueError('无法按旧回执复原，请另建修订。')
        incoming.replace(raw)
        normalized.replace(dest)
        write(receipt,data)
        confirm_received()
    print(dest)


def dispatch(args):
    with exclusive(args.run):
        record=snapshot(args.run)
        task=find_task(record,args.task)
        prompt=check_prompt(args.run,task)
        out=args.run/'generated'/args.task
        if task.get('panels'):
            if args.execute:
                dest=out/'original-layout.png'
                compose_photos(args.run,task,dest)
                return accept(argparse.Namespace(run=args.run,task=args.task,image=dest,engine='local_photos'))
            print(json.dumps(dict(channel='local_photos',panels=task['panels'],size=task['specification']['size'],
                             next='加 --execute 本地排版并回传，不调用外部服务。'),ensure_ascii=False))
            return
        channel=args.channel
        import os
        if channel=='auto':
            channel='dreamina' if os.getenv('DREAMINA_BIN') else 'apiz'
        policy=preflight(task,channel)
        variable='DREAMINA_BIN' if channel=='dreamina' else 'APIZ_BIN'
        binary=os.environ.get(variable,'').strip()
        available=bool(binary and shutil.which(binary))
        command=[binary or '<'+variable+'>','--prompt-file',str(prompt),'--size',policy['size'],'--output-dir',str(out)]
        for asset in task['source_assets']:
            command+=['--image',str(args.run/asset)]
        ledger=args.run/'dispatch'/(args.task+'.json')
        previous=dispatch_event(args.run,args.task)
        if not args.execute:
            print(json.dumps(dict(command=command,preflight=policy,cli_available=available,previous=previous,
                             next='确认通道和费用后显式指定 --channel。使用 deliver receive 回传独立成图。'),ensure_ascii=False))
            return
        if args.channel=='auto':
            raise ValueError('执行上传前请明确指定已授权通道，禁止自动换服务。')
        if previous is not None or (args.run/'receipts'/(args.task+'.json')).exists():
            raise ValueError('该图位已提交或已有回执，请核对原任务，不自动重复扣费。')
        if not available:
            raise ValueError('请先将 '+variable+' 配置为兼容的本机桥接程序。未执行上传。')
        if out.exists() and any(out.iterdir()):
            raise ValueError('该图位已有生成文件，请检查后回传。')
        event=dict(request_id=uuid.uuid4().hex, task=args.task, plan_sha256=record['sha256'],
                   channel=channel,policy=policy,source_ids=task['source_ids'],state='submitted',
                   requested_model=os.getenv('DREAMINA_IMAGE_MODEL' if channel=='dreamina' else 'APIZ_IMAGE_MODEL') or 'CLI default',
                   started=datetime.now(timezone.utc).isoformat())
        write(args.run/'request-ids'/(args.task+'.json'),dict(request_id=event['request_id']))
        write(ledger,event)
        start=time.monotonic()
        try:
            subprocess.run(command,check=True,timeout=1800)
            files=[f for f in out.rglob('*') if f.suffix.lower() in {'.jpg','.jpeg','.png','.webp'}]
            if not files:
                raise ValueError('通道没有返回可用图像，请核对原任务。')
            for path in files:
                with Image.open(path) as image:
                    if getattr(image,'n_frames',1)!=1:
                        raise ValueError('通道返回多帧，需核实原任务。')
                    frame,_=crop_return(ImageOps.exif_transpose(image),task)
                    inspect_image(frame,task['specification']['size'],aspect_tolerance=.01)
            event.update(state='awaiting_receive',outputs=[dict(file=f.relative_to(out).as_posix(),sha256=sha(f)) for f in files])
        except (Exception,KeyboardInterrupt) as err:
            event.update(state='unknown',error=type(err).__name__,
                         partial_files=[f.relative_to(out).as_posix() for f in out.rglob('*') if f.is_file()])
            raise ValueError('执行未确认完成，请先查询原任务，禁止自动重试。') from err
        finally:
            event['elapsed_seconds']=round(time.monotonic()-start,3)
            write(ledger,event)
        print(ledger)

def current_review(run,record,form=None,copy_path=None,review_path=None):
    file=run/'review-head.json'
    if not file.is_file():
        raise ValueError('当前复核索引丢失，请恢复原件或另建任务。')
    head=read(file)
    if (not isinstance(head,dict) or head.get('plan_sha256')!=record['sha256']
            or not {'ocr_sha256','review_id'}<=set(head)):
        raise ValueError('复核索引和当前计划不一致。')
    snapshot_file=run/'ocr-evidence.json'
    expected=head['ocr_sha256']
    if snapshot_file.exists()!=(expected is not None) or (expected is not None and digest(read(snapshot_file))!=expected):
        raise ValueError('OCR 转录快照丢失或已变更，请恢复原始记录后逐项复核。')
    if form is not None and (not isinstance(form,dict) or not isinstance(head['review_id'],str)
            or not re.fullmatch(r'[0-9a-f]{32}',head['review_id']) or form.get('review_id')!=head['review_id']):
        raise ValueError('复核表尚未签发或已被新一轮复核取代，请使用最近一次 review 生成的表。')
    if form is not None and live_input_hash(run,copy_path,review_path)!=head.get('paths_sha256'):
        raise ValueError('复核表或终稿路径与本轮 review 不一致，请使用当前原件。')
    return head


def review_template(record, run=None, copies=None, ocr=None):
    from localized_copy import review_image_text
    if ocr is not None and (not isinstance(ocr,dict) or set(ocr)-{t["id"] for t in record["tasks"]}):
        raise ValueError("OCR 转录单必须按当前任务编号填写。")
    result=dict(reviewer='',plan_sha256=record['sha256'],images={},copies={},
                review_id=current_review(run,record)['review_id'] if run else None)
    for t in record['tasks']:
        row=dict(task_sha256=digest(t), expected_text=t['image_text'],approved=False,sha256='',observation='')
        if run:
            row['sha256']=receipt_for(run,record,t,run/'images'/(t['id']+'.jpg'))['sha256']
        row['ocr']=review_image_text(t['image_text'],(ocr or {}).get(t['id']))
        row['text_observation']=''
        row['ocr_resolution']={k:dict(decision='',observed=None,reason='') for k in row['ocr']['issues'] if k!='missing_ocr'}
        if 'low_or_unknown_confidence' in row['ocr_resolution']:
            row['ocr_resolution']['low_or_unknown_confidence']['observed_original']=None
        result['images'][t['id']]=row
    for k,values in record['copies'].items():
        result['copies'][k]=dict(sha256=digest(copies[k]) if copies else '',approved=False,observation='',
                                language='',facts='',platform='',image_text_by_task=values['image_text_by_task'])
    return result


def migrate_image_text(target, category, source_copy):
    """Only move flat labels to a unique eligible slot. Explicit per-frame copy wins."""
    labels=source_copy.get('image_text',[])
    frames=target['images']
    if not labels or all(isinstance(f,dict) and 'image_text' in f for f in frames):
        return
    if not isinstance(labels,list) or not all(resolved(line) for line in labels):
        raise ValueError('旧版 image_text 需要非空文本数组，请按图位核实。')
    slots=[]
    for i,frame in enumerate(frames):
        if not isinstance(frame,dict):
            raise ValueError('图位需要对象。')
        placement={**target,**{k:frame[k] for k in ('slot','content_entry','cover_format') if k in frame}}
        rule=specification(placement,category).get('rule') or {}
        if rule.get('mode')!='hold' and (rule.get('captions') or rule.get('headline')):
            slots.append(i)
    if len(slots)==1 and not any('image_text' in f for f in frames):
        frames[slots[0]]['image_text']=list(labels)
        return
    raise ValueError(f'旧版 image_text 无法唯一对应，允许叠字的图位序号为 {[n+1 for n in slots]}。'
                     '请逐图传 image_text，禁字或不再使用时传空数组。')


def check_receipt_set(run, record):
    allowed={t['id']+'.json' for t in record['tasks']}
    extra={f.name for f in (run/'receipts').glob('*.json') if f.is_file()}-allowed
    if extra:
        raise ValueError('存在不属于本计划的回执，请核对 '+', '.join(sorted(extra)))


def canonical_copy(copies):
    if not isinstance(copies,dict):
        raise ValueError('终稿须为按目标编号组织的对象。')
    result={}
    for key,submitted in copies.items():
        if not isinstance(submitted,dict):
            raise ValueError(key+' 终稿须为对象。')
        item=dict(submitted)
        if 'name' in item:
            if 'title' in item and item['title']!=item['name']:
                raise ValueError(key+' 的 name 与 title 冲突，请先确认。')
            item['title']=item.pop('name')
        result[key]=item
    return result


def review(args):
    from visual_review import duplicate_review
    with exclusive(args.run):
        record=snapshot(args.run)
        check_receipt_set(args.run,record)
        current_review(args.run,record)
        if (args.run/'delivery').exists():
            raise ValueError('已有正式交付。请保留历史复核并在新的任务目录中修订。')
        if args.dest.exists():
            raise ValueError('复核草稿已存在，请另选新文件。')
        copies=read(args.copy)
        canonical=getattr(args,'canonical_copy',None)
        reserved={(args.run/name).resolve() for name in ('review-head.json','ocr-evidence.json','delivery-check.json')}
        if any(path and path.resolve() in reserved for path in [args.copy,canonical,args.dest]):
            raise ValueError('请选择独立的文案及复核文件，不能使用保留文件名。')
        if canonical:
            if canonical.exists() or canonical.resolve()==args.dest.resolve():
                raise ValueError('标准化终稿需要独立的新文件。')
            copies=canonical_copy(copies)
        paths=live_input_hash(args.run,canonical or args.copy,args.dest)
        evaluate_copy(record,copies)
        supplied=read(args.ocr) if getattr(args,'ocr',None) else None
        saved=args.run/'ocr-evidence.json'
        if saved.is_file():
            previous=read(saved)
            if supplied is not None and (not isinstance(supplied,dict) or
                    any(k not in supplied or supplied[k]!=v for k,v in previous.items())):
                raise ValueError('已记录的 OCR 转录不能清空或改写，请逐项核实疑点或另建修订。')
            if supplied is None:
                supplied=previous
        review=review_template(record,args.run,copies,supplied)
        comparison={}
        for key in record['copies']:
            slots=[(t['id'],args.run/'images'/(t['id']+'.jpg')) for t in record['tasks']
                   if t['target']==key and t['slot'] in ('hero','gallery')]
            if len(slots)<2:
                continue
            out=args.dest.with_name(args.dest.name+'.'+key+'.html')
            if out.exists() or (canonical and canonical.resolve()==out.resolve()):
                raise ValueError('近似图对照页已存在或重名，请换新复核文件名。')
            comparison[key]=(out,slots)
        review['visual_comparison']={}
        for key,(out,slots) in comparison.items():
            out.parent.mkdir(exist_ok=True,parents=True)
            review['visual_comparison'][key]=dict(file=out.name,pairs=duplicate_review(slots,out))
        if canonical:
            write(canonical,copies)
            print('请审阅此标准化终稿，并用于 finish --copy',canonical)
        if supplied is not None:
            if saved.resolve() in (args.dest.resolve(),args.copy.resolve()) or (canonical and canonical.resolve()==saved.resolve()):
                raise ValueError('ocr-evidence.json 为保留文件，请另选输入和输出。')
            write(saved,supplied)
        review['review_id']=uuid.uuid4().hex
        write(args.dest,review)
        write(args.run/'review-head.json',dict(plan_sha256=record['sha256'],review_id=review['review_id'],paths_sha256=paths,
                ocr_sha256=digest(supplied) if supplied is not None else None))
        print(args.dest)


def evaluate_copy(record,copies):
    if not isinstance(copies,dict) or set(copies)!=set(record['copies']):
        raise ValueError('终稿必须包含且仅包含当前目标。')
    results={}
    for key,value in record['copies'].items():
        proposed=copies[key]
        if not isinstance(proposed,dict) or not proposed or set(proposed)-set(FIELDS):
            raise ValueError(key+' 终稿须为非空对象，仅允许标准字段，请将 name 转换为 title 后再审。')
        expected=[s for lines in value['image_text_by_task'].values() for s in lines]
        if proposed.get('image_text',[])!=expected:
            raise ValueError(key+' 图内文字与冻结图位不符，请检查叠字开关、句数和顺序。')
        result=prepare_copy(record['product'],value['locale'],value['channel'],market=value['market'],
                            copy=proposed,evidence=record['evidence_by_target'][key])
        if result['status']!='needs_review' or digest(result['copy'])!=digest(proposed):
            raise ValueError(key+' 文案缺失、含未核事实或格式不符。'+str(result.get('gaps',[]))+
                             str([i['message'] for i in result['issues'] if i['severity']=='error']))
        results[key]=result
    return results


def reviewed(item, checksum):
    return (isinstance(item,dict) and item.get('sha256')==checksum and item.get('approved') is True
            and visible_text(item.get('observation')) and not scan_copy(item['observation'])['hard'])


def validate_review(record,review,rows,copies,ocr=None):
    if (not isinstance(review,dict) or not reviewer_ok(review.get('reviewer'))
            or review.get('plan_sha256')!=record['sha256']):
        raise ValueError('复核人为空或复核表已过期，请按本次 plan 生成审核表。')
    expected=review_template(record,ocr=ocr)
    for name in ('images','copies'):
        actual=review.get(name)
        if not isinstance(actual,dict) or set(actual)!=set(expected[name]):
            raise ValueError('复核表的 '+name+' 必须与任务一一对应。')
        for k,baseline in expected[name].items():
            item=actual[k]
            checksum=rows[k]['sha256'] if name=='images' else digest(copies[k])
            if not reviewed(item,checksum):
                raise ValueError(k+' 缺当前版本的明确通过结论、摘要或有效观察。')
            for field in ('task_sha256','expected_text','image_text_by_task'):
                if field in baseline and item.get(field)!=baseline[field]:
                    raise ValueError(k+' 图位或期望文字与复核表冲突。')
            if name=='images' and (not visible_text(item.get('text_observation')) or scan_copy(item['text_observation'])['hard']):
                raise ValueError(k+' 请记录实际图中文字和原有标签的核对结果。')
            if name=='images':
                check_ocr(item,baseline['ocr'],k)
            if name=='copies' and not all(visible_text(item.get(f)) and not scan_copy(item[f])['hard']
                                         for f in ('facts','language','platform')):
                raise ValueError(k+' 缺语言、事实或平台的复核依据。')


def group_checks(record, rows):
    issues=[]
    for i,target in enumerate(record['targets'],1):
        key=f'target-{i:02}'
        tasks=[t for t in record['tasks'] if t['target']==key]
        gallery=[t for t in tasks if t['slot'] in ('hero','gallery')]
        if target.get('complete_live_set') is True:
            if target['platform']!='tmall' or target['market']!='CN':
                raise ValueError('成套直播预告仅适用天猫 CN。')
            complete_covers(target)
        if not gallery:
            continue
        if sum(t['slot']=='hero' for t in gallery)>1 or (any(t['slot']=='hero' for t in gallery) and gallery[0]['slot']!='hero'):
            issues.append(key+' 首图只能出现一次并排在附图之前')
        spec=gallery[0]['specification']
        limits=spec['gallery_set']
        n=len(gallery)
        if not limits.get('min',0)<=n<=limits.get('max',999):
            issues.append(key+' 图组数量未满足构图配置')
        if limits.get('distinct'):
            for field in ('input_sha256','sha256','pixel_sha256','source_pixels'):
                hashes={rows[t['id']][field] if field!='source_pixels' else
                        rows[t['id']]['quality']['pixel_sha256'] for t in gallery}
                if len(hashes)!=n:
                    issues.append(key+' 图组存在重复成图，不能计为独立角度。')
                    break
        for t in gallery:
            for rule in t['specification']['upload_rules']:
                if rule.get('status')=='verified' and rule.get('level')=='required':
                    if (rule['key']=='min_count' and n<rule['value']) or (rule['key']=='max_count' and n>rule['value']):
                        issues.append(key+' 图组数量未满足 '+rule['id'])
    if issues:
        raise ValueError('，'.join(sorted(set(issues))))


def copy_text(copies):
    return '\n\n'.join(k+'\n'+json.dumps(v,ensure_ascii=False,indent=2) for k,v in copies.items())


def verify_package(folder, record=None):
    manifest=read(folder/'manifest.json')
    if manifest.get('schema')!='delivery/v2' or manifest.get('status')!='reviewed_delivery':
        raise ValueError('此交付缺少新版核验依据。请保留历史包并重新建单复核。')
    names=set(manifest['files'])|{'manifest.json'}
    with zipfile.ZipFile(folder/'delivery.zip') as z:
        if len(z.namelist())!=len(names) or set(z.namelist())!=names or z.testzip():
            raise ValueError('ZIP 文件集合或 CRC 异常。')
        for k in names:
            data=z.read(k)
            if (folder/k).read_bytes()!=data or (k!='manifest.json' and hashlib.sha256(data).hexdigest()!=manifest['files'][k]):
                raise ValueError('交付包与清单不一致 '+k)
    copies=read(folder/'copy.json')
    rv=read(folder/'review.json')
    cr=read(folder/'copy-review.json')
    product=read(folder/'product-data.json')
    specs=read(folder/'specifications.json')
    tasks={s['id']:s for s in specs}
    rows={r['task']:r for r in manifest['images']}
    if (len(rows)!=len(manifest['images']) or len(tasks)!=len(specs) or set(rows)!=set(tasks)
            or set(rows)!=set(rv['images']) or set(copies)!=set(rv['copies']) or set(cr)!=set(copies)
            or {s['target'] for s in specs}!=set(copies) or product['sku']!=manifest['sku']
            or not reviewer_ok(rv.get('reviewer')) or rv['plan_sha256']!=manifest['plan_sha256']
            or (folder/'copy.txt').read_text('utf8')!=copy_text(copies)):
        raise ValueError('交付范围、目标或复核清单不一致。')
    for k,row in rows.items():
        s=tasks[k]
        if (row['file']!='images/'+k+'.jpg' or row['sha256']!=manifest['files'][row['file']]
                or row['sku']!=manifest['sku'] or row['target']!=s['target'] or row['slot']!=s['slot']
                or row['plan_sha256']!=manifest['plan_sha256'] or not reviewed(rv['images'][k],row['sha256'])
                or rv['images'][k]['task_sha256']!=row['task_sha256'] or rv['images'][k]['expected_text']!=s['image_text']):
            raise ValueError('交付图位绑定异常 '+k)
        file_checks(folder/row['file'],s['specification'],s['slot'])
    for k,content in copies.items():
        mapping={s['id']:s['image_text'] for s in specs if s['target']==k}
        if (not reviewed(rv['copies'][k],digest(content)) or cr[k]['copy']!=content or cr[k]['status']!='reviewed'
                or cr[k]['review']['observations']!=rv['copies'][k] or rv['copies'][k]['image_text_by_task']!=mapping
                or content.get('image_text',[])!=[line for lines in mapping.values() for line in lines]):
            raise ValueError('交付稿与复核版本不符 '+k)
    if record:
        if record['sha256']!=manifest['plan_sha256'] or {t['id'] for t in record['tasks']}!=set(rows):
            raise ValueError('交付与冻结任务不符。')
        for t in record['tasks']:
            if any(rows[t['id']].get(k)!=v for k,v in binding(record,t).items()):
                raise ValueError('交付任务编号或版本不符。')
        validate_review(record,rv,rows,copies,read(folder/'ocr-evidence.json') if 'ocr-evidence.json' in names else None)
        group_checks(record,rows)
    return manifest


def publish(args, record, stage):
    check_receipt_set(args.run,record)
    rows={}
    (stage/'images').mkdir(parents=True)
    (stage/'prompts').mkdir()
    for t in record['tasks']:
        k=t['id']
        if t['state']!='awaiting_image':
            raise ValueError(k+' '+t.get('reason','入口待核'))
        filename='images/'+k+'.jpg'
        if not (args.run/filename).is_file():
            raise ValueError(k+' 缺成图，请补交。')
        shutil.copyfile(args.run/filename,stage/filename)
        rows[k]=receipt_for(args.run,record,t,stage/filename)
        (stage/'prompts'/(k+'.txt')).write_text(t['prompt'],'utf8')
    group_checks(record,rows)
    copies=read(args.copy)
    results=evaluate_copy(record,copies)
    rv=read(args.review)
    current_review(args.run,record,rv,args.copy,args.review)
    observed=read(args.run/'ocr-evidence.json') if (args.run/'ocr-evidence.json').exists() else None
    validate_review(record,rv,rows,copies,observed)
    if observed is not None:
        write(stage/'ocr-evidence.json',observed)
    for k,res in results.items():
        res.update(machine_status=res['status'], status='reviewed',
                   review=dict(status='reviewed',observations=rv['copies'][k]))
    write(stage/'copy.json',copies)
    (stage/'copy.txt').write_text(copy_text(copies),'utf8')
    write(stage/'copy-review.json',results)
    write(stage/'review.json',rv)
    product=record['product']
    fields=('sku','name','parent','category','categories','common','localized','channels','evidence',
            'demo_only','locked_features','unknown','confirmed')
    write(stage/'product-data.json',{**{k:product.get(k) for k in fields},'claim_evidence':record['evidence'],
          'target_claim_evidence':record['evidence_by_target']})
    write(stage/'specifications.json',[{k:t[k] for k in ('id','target','category','platform','market','slot',
        'locale','specification','image_text')} for t in record['tasks']])
    files={f.relative_to(stage).as_posix():sha(f) for f in stage.rglob('*') if f.is_file()}
    write(stage/'manifest.json',dict(schema='delivery/v2',sku=product['sku'],demo_only=bool(product.get('demo_only')),
          plan_sha256=record['sha256'],images=list(rows.values()),status='reviewed_delivery',
          live_inputs_sha256=live_input_hash(args.run,args.copy,args.review),
          platform_upload='未执行',files=files,asset_evidence=product.get('evidence',[])))
    with zipfile.ZipFile(stage/'delivery.zip','w',zipfile.ZIP_DEFLATED) as z:
        for key in sorted([*files,'manifest.json']):
            z.write(stage/key,key)
    verify_package(stage,record)


def verify_current(run, record, copy_path, review_path, folder=None):
    check_receipt_set(run,record)
    folder=folder or run/'delivery'
    manifest=read(folder/'manifest.json')
    if live_input_hash(run,copy_path,review_path)!=manifest.get('live_inputs_sha256'):
        raise ValueError('当前审核或终稿路径已变更，不能用旧副本重置当前复核。')
    current=run/'ocr-evidence.json'
    if (current.exists()!=('ocr-evidence.json' in manifest['files']) or
            (current.exists() and digest(read(current))!=digest(read(folder/'ocr-evidence.json')))):
        raise ValueError('当前 OCR 核对记录已变化，需重新审核。')
    submitted=read(copy_path)
    rv=read(review_path)
    current_review(run,record,rv,copy_path,review_path)
    if digest(submitted)!=digest(read(folder/'copy.json')) or digest(rv)!=digest(read(folder/'review.json')):
        raise ValueError('本次文案或复核意见与历史交付不一致，当前需复审。原 ZIP 保留。')
    if record:
        for t in record['tasks']:
            row=receipt_for(run,record,t,run/'images'/(t['id']+'.jpg'))
            archived=next(r for r in manifest['images'] if r['task']==t['id'])
            if row!=archived:
                raise ValueError('本次回执与已交付版本不一致。')
        # Re-open sources after the slower pixel checks. No writable archive becomes current here.
        if snapshot(run)['sha256']!=record['sha256']:
            raise ValueError('打包时冻结任务已改变。')
        for t in record['tasks']:
            check_prompt(run,t)
        for row in manifest['images']:
            k=row['task']
            if (sha(run/row['file'])!=row['sha256'] or sha(run/'originals'/(k+'.bin'))!=row['input_sha256']
                    or read(run/'receipts'/(k+'.json'))!=row):
                raise ValueError(k+' 打包时成图、母版或回执已变化。')
        current_review(run,record,rv,copy_path,review_path)


def finish(args):
    with exclusive(args.run):
        final=args.run/'delivery'
        attempt=uuid.uuid4().hex
        def report(status,issues,**kwargs):
            result=dict(attempt_id=attempt,status=status,issues=issues,**kwargs)
            write(args.run/'attempts'/(attempt+'.json'),result)
            write(args.run/'delivery-check.json',result)
        def ref(path):
            import os
            try:
                return os.path.relpath(path.resolve(),args.run.resolve())
            except ValueError:
                return str(path.resolve())
        inputs=dict(copy=ref(args.copy),review=ref(args.review))
        report('running',[],inputs=inputs)
        try:
            record=snapshot(args.run)
            live_input_hash(args.run,args.copy,args.review)
            if final.exists():
                verify_package(final,record)
                verify_current(args.run,record,args.copy,args.review)
            else:
                with tempfile.TemporaryDirectory(dir=args.run) as tmp:
                    stage=Path(tmp)/'delivery'
                    publish(args,record,stage)
                    verify_current(args.run,record,args.copy,args.review,stage)
                    if digest(read(stage/'copy.json'))!=digest(read(args.copy)) or digest(read(stage/'review.json'))!=digest(read(args.review)):
                        raise ValueError('打包时输入已变化，请重新审核。')
                    if ((stage/'ocr-evidence.json').exists()!=(args.run/'ocr-evidence.json').exists() or
                            ((stage/'ocr-evidence.json').exists() and digest(read(stage/'ocr-evidence.json'))!=digest(read(args.run/'ocr-evidence.json')))):
                        raise ValueError('打包时转录记录已变更。')
                    stage.rename(final)
            report('reviewed_delivery',[],inputs=inputs,zip_sha256=sha(final/'delivery.zip'),
                   manifest_sha256=sha(final/'manifest.json'),demo_only=bool(record['product'].get('demo_only')))
        except (ValueError,TypeError,AttributeError,KeyError,OSError,zipfile.BadZipFile) as exc:
            report('needs_review',[str(exc)],inputs=inputs)
            raise ValueError('交付待补齐，详见 delivery-check.json。'+str(exc)) from exc
        print(final/'delivery.zip')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='action',required=True)
    p=sub.add_parser('plan');p.add_argument('--product',type=Path,required=True);p.add_argument('--request',type=Path,required=True);p.add_argument('--sku',required=True)
    p=sub.add_parser('receive')
    p.add_argument('--request-id',help='派发记录中的原始请求编号')
    p.add_argument('--replacement-reason',help='已核实的外部修图或人工替换原因，须同时提供请求编号')
    p.add_argument('--task',required=True);p.add_argument('--image',type=Path,required=True);p.add_argument('--engine',required=True)
    p=sub.add_parser('dispatch');p.add_argument('--task',required=True);p.add_argument('--channel',choices=['auto','dreamina','apiz'],default='auto');p.add_argument('--execute',action='store_true')
    p=sub.add_parser('review');p.add_argument('--canonical-copy',type=Path);p.add_argument('--ocr',type=Path);p.add_argument('--copy',type=Path,required=True);p.add_argument('--dest',type=Path,required=True)
    p=sub.add_parser('finish');p.add_argument('--copy',type=Path,required=True);p.add_argument('--review',type=Path,required=True)
    for p in sub.choices.values():p.add_argument('--run',type=Path,required=True)
    args=parser.parse_args();args.run=args.run.resolve()
    globals()[args.action](args)


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,OSError,TypeError,AttributeError) as error:
        sys.exit(str(error))
