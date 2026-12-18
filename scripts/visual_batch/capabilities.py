"""Inspect the actual role, evidence and reference coverage available in the current installation."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

from intake import ROOT, read, references, write

SKILL = ROOT.parents[1]
RESEARCH = SKILL / "references/market-research"


def config(directory, label):
    files=list(directory.glob("*"+label+".md"))
    if len(files)!=1:
        raise ValueError("站点配置数量错误："+directory.name)
    match = re.search(r"^" + chr(96)*3 + r"json\s*\n(.*?)\n" + chr(96)*3,
                      files[0].read_text("utf8"),re.S|re.M)
    if not match:
        raise ValueError("站点配置缺少 JSON："+directory.name)
    return json.loads(match[1])


def roles():
    result=[]
    for directory in sorted((SKILL/"platforms").iterdir()):
        if not directory.is_dir() or not list(directory.glob("*构图.md")):
            continue
        site=directory.name
        plan=config(directory,"构图")
        profile=config(directory,"规则")
        for i,item in enumerate(plan["gallery_sequence"],1):
            role=item
            if site=="wildberries" and item=="dimensions":
                role="size"
            recipe=plan["roles"].get(role)
            state="仅策划"
            needs=[]
            if recipe:
                needs=["本款已核原照和商品卡，检查适用图位的有效像素与画幅"]
                if recipe.get("requires_brief"):
                    needs.append("逐图分镜")
                if recipe.get("evidence_topic"):
                    needs.append("已核本款证据 "+recipe["evidence_topic"])
                if recipe.get("needs_other_view"):
                    needs.append("独立角度 extra_images."+role)
                if recipe["capability"]=="source_detail":
                    needs.append("实物局部裁切区 crops."+role)
                if recipe["capability"]=="reference_edit":
                    needs.append("宿主工具或等效已核母版回传")
                state="直接可执行" if len(needs)==1 else "满足条件后可执行"
            elif site=="wildberries" and item=="scene":
                needs=["按场景用途判断是否另选 use，不能自动映射。"]
            else:
                needs=["缺少当前平台执行角色，可交付分镜。"]
            result.append(dict(platform=site,market=profile["market"],order=i,planned=item,
                               state=state,role=role if recipe else None,
                               capability=recipe.get("capability") if recipe else None,
                               prerequisites=needs,default=role in plan["default_roles"],
                               config=str(directory.relative_to(SKILL).as_posix())))
    return result


def coverage(custom=None, weights=None):
    catalog=read(ROOT/"catalog.json")
    db=references(custom,catalog)
    rows=[]
    for key,name in catalog.items():
        cases=db["cases"][db["labels"]==key]
        score=0
        if weights is not None:
            factors=weights.get(key,{})
            if not isinstance(factors,dict) or any(type(x) not in (int,float) or x<0 for x in factors.values()):
                raise ValueError("优先级需为品类到非负分值的对象。")
            score=sum(factors.values())
        rows.append(dict(category=key,name=name,images=len(cases),cases=len(set(cases)),
                         priority=score,missing_to_three=max(0,3-len(set(cases)))))
    rows.sort(key=lambda r:(-r["priority"],r["cases"],r["category"]))
    return dict(categories=len(rows),covered=sum(r["images"]>0 for r in rows),
                three_cases=sum(r["cases"]>=3 for r in rows),images=len(db["labels"]),
                cases=len(set(db["cases"])),has_priority_data=weights is not None,rows=rows)


def research():
    idx=read(RESEARCH/"index.json")
    observations={}
    samples=read(RESEARCH/"cases.json")
    for key in idx["cases"]:
        sample=samples[key]
        observations[key]=dict(channel=sample.get("platform"),scope=sample.get("region"),
                entry=sample.get("type"),evidence=sample.get("grade"),url=sample.get("url") or None,
                observed_at=sample.get("date"),category=sample.get("refs"),
                record="references/market-research/cases.json",case_id=key)
    rows=[]
    for site in idx["channels"]:
        values=read(RESEARCH/"platforms"/(site+".json"))
        combinations={r["rid"]:r for r in values["combinations"]}
        for key in idx["categories"]:
            original=combinations.get(key,{})
            level=original.get("level","本组合未取样")
            rows.append(dict(platform=site,category=key,level=level,same=original.get("same",[]),
                             other=original.get("other",[]), sequence=original.get("seq")))
    return dict(total=len(rows),excluded=idx.get("excluded",{}),by_level=dict(Counter(r["level"] for r in rows)),
                rows=rows,sources=observations,
                scope="研究资料仅供选型。文字、海报和外站示例无法证实当前 SKU。空日期或链接表示待核。")


def build(custom=None, weights=None):
    folder=SKILL/"references/creative-cases"
    templates=[]
    for item in read(folder/"index.json")["cases"]:
        actual=[img for img in item["image_paths"] if (folder/img).is_file()]
        templates.append(dict(id=item["id"],slots=item["slots"],requires=item["requirements"],
              images=actual,status="有示例成图" if actual else "仅模板",review=item["fact_checks"]))
    listing=roles()
    return dict(roles=listing,role_counts=dict(Counter(item["state"] for item in listing)),
                reference_coverage=coverage(custom,weights),research=research(),templates=templates)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--references",type=Path,help="可选本地增量库")
    parser.add_argument("--weights",type=Path,help="可选品类优先级评分表")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():
        raise ValueError("请指定新清单路径。")
    result=build(args.references,read(args.weights) if args.weights else None)
    write(args.out,result)
    print(json.dumps(dict(roles=result["role_counts"],
                research=result["research"]["by_level"],
                reference_coverage=result["reference_coverage"]["covered"]),ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise SystemExit(str(exc))
