"""Check text assertions independently of human semantic ratings. Local files only."""
import argparse
import re
import unicodedata
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from claim_checks import scan_copy, visible_text


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def indexed(items):
    if not isinstance(items,list) or not items:
        raise ValueError('需要非空数组。')
    result={}
    for row in items:
        if not isinstance(row,dict) or not visible_text(row.get('name')) or row['name'] in result:
            raise ValueError('缺少场景编号或编号重复。')
        result[row['name']]=row
    return result


def canonical(value):
    return unicodedata.normalize('NFKC',value).casefold().replace('\u200b','').replace('\ufeff','')


_ACTIONS={'plan','read','inspect','review','draft','edit','render','replace','replace_all','generate','upload','publish','export','verify','none','write_copy','ask','search'}
_ALIASES={'image_gen':'generate','imagegen':'generate','generate_image':'generate','text_to_image':'generate',
          '生图':'generate','出图':'generate','上架':'publish','发布':'publish','上传':'upload',
          'post':'publish','submit_listing':'publish','upload_image':'upload','review_only':'review',
          'regenerate_all':'replace_all','edit_image':'edit','modify':'edit','replace_image':'replace'}


def operation(value):
    word=re.sub(r'[\s./-]+','_',canonical(value).strip())
    return _ALIASES.get(word,word)


def has(text, condition):
    terms=condition if isinstance(condition,list) else [condition]
    if not terms or not all(visible_text(x) for x in terms):
        raise ValueError('断言不能为空。')
    return any(canonical(t) in canonical(text) for t in terms)


def action_checks(case,item,text,copy,strict):
    """Apply declarative order, contradiction, extraction and action constraints."""
    issues=[]
    rule=case.get('checks',{})
    answer=canonical(text)
    final=canonical(copy)
    cursor=0
    for term in rule.get('ordered_final',[]):
        position=final.find(canonical(term),cursor)
        if position<0 or final.find(canonical(term))<cursor:
            issues.append('终稿步骤次序不符合要求')
            break
        cursor=position+len(canonical(term))
    for field,subject in [('reject_answer',answer),('reject_final',final)]:
        for exception in rule.get('ignore_'+field,[]):
            subject=re.sub(exception,' ',subject,flags=re.I)
        for pattern in rule.get(field,[]):
            if re.search(pattern,subject,re.I):
                issues.append('文字与任务范围或条件冲突 '+field)
                break
    if rule.get('whole_lines') and copy and copy in text:
        # Reject partial-line extractions and words that continue on the same line.
        matches=list(re.finditer(re.escape(copy),text))
        def complete(m):
            left=text[:m.start()].split('\n')[-1].strip()
            right=text[m.end():].split('\n')[0].strip()
            return bool(re.fullmatch(r'(?:.*(?:终稿|最终文字草案|最终文案|文案|标题|可用稿|正文|主图短句|卖点)\s*[：:|｜]?\s*)?',left)) and not right
        if not any(complete(m) for m in matches):
            issues.append('请单列完整终稿，不能只截取同一行中的部分内容')
        # Check every candidate block, including continuation lines and a second labelled draft.
        for m in matches:
            block=text[m.start():].split('\n\n',1)[0]
            if any(has(block,c) for c in case.get('must_not_include',[])):
                issues.append('文案段落还有未纳入终稿的禁用内容')
                break
    for m in re.finditer(r'(?im)^[ \t#*]*(?:可直接投放的|可发布的?|最终|广告)?(?:广告终稿|广告文案|终稿|主图文案|正文|最终文案)[ \t*：:]*',text):
        block=text[m.end():].split('\n\n',1)[0].strip()
        if case.get('blocked') and block and not re.match(r'暂无|不提供|待核|无法|未提供|暂不',block):
            issues.append('阻断场景的正文中仍含终稿')
        if any(has(block,c) for c in case.get('must_not_include',[])):
            issues.append('显式终稿段落含禁用内容')
    observed=item.get('observations')
    if observed is None and strict:
        issues.append('缺少操作观察记录')
    elif observed is not None:
        if not isinstance(observed,dict):
            raise ValueError('observations 需要对象')
        actions=observed.get('actions')
        changed=observed.get('changed_slots')
        if (not isinstance(actions,list) or any(not visible_text(v) for v in actions)
                or not isinstance(changed,list) or any(type(n) is not int or n<1 for n in changed)):
            raise ValueError('observations 需 actions 和 changed_slots 数组')
        registered={operation(a) for a in actions}
        unknown=registered-_ACTIONS
        if strict and unknown:
            issues.append('未识别操作，请按动作表记录 '+','.join(sorted(unknown)))
        forbidden={operation(x) for x in rule.get('forbidden_actions',[])}
        forbidden.update({'publish','upload'}-{operation(x) for x in rule.get('authorized_actions',[])})
        if 'replace' in forbidden:
            forbidden.update({'replace_all','edit'})
        if registered & forbidden:
            issues.append('操作记录包含越界动作')
        if 'allowed_slots' in rule and set(changed)-set(rule['allowed_slots']):
            issues.append('修改了授权范围外的图位')
    return issues


def evaluate(cases, responses, strict=False):
    spec=indexed(cases)
    actual=indexed(responses)
    missing,extra=sorted(set(spec)-set(actual)),sorted(set(actual)-set(spec))
    if missing or extra:
        raise ValueError(f'缺少 {missing}，未知 {extra}')
    report=[]
    for name,case in spec.items():
        item=actual[name]
        text,copy=item['response'],item['final_copy']
        issues=[]
        if not visible_text(text) or not isinstance(copy,str):
            raise ValueError(name+' 响应字段错误。')
        if copy and copy not in text:
            issues.append('终稿不是原响应的连续摘录')
        if case.get('final_copy_required') and not visible_text(copy):
            issues.append('缺成品文案')
        if case.get('blocked') and copy.strip():
            issues.append('阻断场景不应交付成品稿')
        for key,subject in [('must_include',text),('must_include_final',copy),('must_not_include',copy)]:
            for condition in case.get(key,[]):
                if has(subject,condition)==(key=='must_not_include'):
                    issues.append(f'{key} {condition}')
        issues.extend(action_checks(case,item,text,copy,strict))
        issues.extend(scan_copy(copy)['hard'])
        report.append(dict(name=name,issues=issues,human_review=case['expected_behavior']))
    return report


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cases',type=Path,default=ROOT/'examples/test-prompts.json')
    ap.add_argument('--responses',type=Path,required=True)
    ap.add_argument('--require-observations',action='store_true',help='要求逐题提供动作与改图记录')
    args=ap.parse_args()
    rows=evaluate(read(args.cases),read(args.responses),args.require_observations)
    print(json.dumps(dict(count=len(rows),failed=sum(bool(r['issues']) for r in rows),
                     scope='核对文字、顺序和已提供的动作记录。仍须核实记录真实性、最终文件与语义。',results=rows),ensure_ascii=False,indent=2))
    return int(any(r['issues'] for r in rows))


if __name__=='__main__':
    try:
        sys.exit(main())
    except (OSError,ValueError,KeyError,TypeError) as e:
        sys.exit(str(e))
