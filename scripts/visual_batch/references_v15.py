"""Offline reference indexing and isolated ranking evaluation. Never fetch remote content."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import tempfile

import numpy as np

from intake import ROOT, read, write, sha
from label_text import category_decision, matches
from vision import descriptor, suggest

FIELDS = ("category", "sku", "family", "source", "usage", "reviewer", "file")
KEYS = ("vectors", "thumbs", "labels", "cases")


def builtin():
    with np.load(ROOT/"visual-index.npz", allow_pickle=False) as z:
        return {k:z[k] for k in KEYS}


def _features(manifest, catalog):
    info = read(manifest)
    if not isinstance(info, list) or not info:
        raise ValueError("参考清单必须是非空 JSON 数组。")
    for i, item in enumerate(info, 1):
        if not isinstance(item,dict) or any(not isinstance(item.get(k),str) or not item[k].strip() for k in FIELDS):
            raise ValueError(f"第 {i} 条需逐项记录 " + ", ".join(FIELDS))
        row = {k:item[k].strip() for k in FIELDS}
        if row["category"] not in catalog:
            raise ValueError(f"第 {i} 条品类编号不在目录。")
        image = (manifest.parent / row["file"]).resolve()
        if not image.is_file() or image.suffix.lower() not in (".png",".jpg",".jpeg",".webp"):
            raise ValueError(f"第 {i} 条需要可读取的本地 JPEG/PNG/WebP。")
        checksum = sha(image)
        if "sha256" in item and item["sha256"] != checksum:
            raise ValueError(f"第 {i} 条原图摘要不一致。")
        vector, thumb, meta = descriptor(image)
        if sha(image) != checksum:
            raise ValueError(f"第 {i} 条原图正在修改，请重新采集。")
        row.update(sha256=checksum, pixel_sha256=meta["pixel_sha256"], contrast=meta["contrast"])
        row["file"] = image.name
        for k in ("title","ocr","base_case","manual_category"):
            if k in item:
                if not isinstance(item[k],str) or not item[k].strip():
                    raise ValueError(f"{k} 需要非空文本。")
                row[k] = item[k].strip()
        if row.get("manual_category", row["category"]) not in catalog:
            raise ValueError("人工复核结果不在品类目录。")
        yield row, vector, thumb


def _load(directory, catalog):
    meta = read(directory/"reference-index.json")
    file = directory/"features.npz"
    if meta.get("schema") != "visual-references/v1" or meta.get("features_sha256") != sha(file):
        raise ValueError("参考库版本或特征摘要不同。")
    records = meta["records"]
    with np.load(file,allow_pickle=False) as z:
        vectors, thumbs = z["vectors"], z["thumbs"]
        if z["metadata_sha256"].item() != _records_hash(records):
            raise ValueError("参考库来源记录已改变。")
    if not records or vectors.shape != (len(records), 900) or thumbs.shape != (len(records), 576):
        raise ValueError("参考库特征与来源数量不符。")
    for row, vector, thumb in zip(records, vectors, thumbs):
        if row["category"] not in catalog:
            raise ValueError("请检查参考库所需的扩展品类表。")
        yield row, vector, thumb


def _records_hash(data):
    import hashlib
    return hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def register(manifest, out, previous=None):
    catalog = read(ROOT/"catalog.json")
    if out.exists():
        raise ValueError("请指定新目录，不覆盖旧库。")
    prior = list(_load(previous, catalog)) if previous else []
    rows, vectors, thumbs = [], [], []
    owners, classes, pixels = {}, {}, {}
    known = {r["sha256"] for r in read(ROOT/"reference-sources.json")}
    for row,vec,thumb in prior+list(_features(manifest,catalog)):
        family, sku, category = row["family"], row["sku"], row["category"]
        if owners.setdefault(sku,family)!=family or classes.setdefault(family,category)!=category:
            raise ValueError("同一 SKU 跨族或同一族跨品类，请核对归属。")
        if row["sha256"] in known:
            raise ValueError("图片已在内置库中，不能计为新增参考。")
        pixel = row["pixel_sha256"]
        if pixel in pixels:
            previous_row = pixels[pixel]
            if (previous_row["sku"],previous_row["category"]) != (sku,category):
                raise ValueError("同一像素图跨 SKU，须先确认商品归属。")
            if (previous_row["source"], previous_row["usage"]) != (row["source"],row["usage"]):
                raise ValueError("同图来源或使用范围不一致，请先核对。")
            continue
        pixels[pixel]=row
        rows.append(row)
        vectors.append(vec)
        thumbs.append(thumb)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        directory=Path(temp)/"index"
        directory.mkdir()
        path=directory/"features.npz"
        np.savez_compressed(path, vectors=np.stack(vectors), thumbs=np.stack(thumbs),
                            metadata_sha256=_records_hash(rows))
        write(directory/"reference-index.json",dict(schema="visual-references/v1",
              features_sha256=sha(path), records=rows, families=len(classes), skus=len(owners),
              images=len(rows), scope="仅作为分类参考。使用范围及来源见每条记录。"))
        directory.rename(out)
    return dict(images=len(rows), families=len(classes), skus=len(owners), added=len(rows)-len(prior))


def expand(db, directory, catalog):
    if directory.is_file():
        if directory.name!="reference-index.json":
            raise ValueError("指定参考目录或其 reference-index.json。")
        directory=directory.parent
    rows=list(_load(directory,catalog))
    extra = dict(vectors=[v for _,v,_ in rows], thumbs=[t for _,_,t in rows],
                 labels=[r["category"] for r,_,_ in rows], cases=["merchant/"+r["family"] for r,_,_ in rows])
    return {k:np.concatenate((db[k],np.asarray(extra[k]))) for k in KEYS}


def _isolated(db, features, exclude):
    """Exclude the family plus all indexed cases with exact/near-identical reference frames."""
    for vec,thumb,meta in features:
        diff=np.mean(np.abs(db["thumbs"]-thumb),axis=1)
        near=(diff<.021)&((db["vectors"]@vec)>.985)
        exclude.update(db["cases"][near].tolist())
    keep=~np.isin(db["cases"],list(exclude))
    return {k:db[k][keep] for k in KEYS}


def _metrics(rows):
    total=len(rows)
    accepted=[r for r in rows if r["proposed"]]
    manual=[r for r in rows if r.get("manual") and r["proposed"]]
    top1=sum(r["ranked"][:1]==[r["expected"]] for r in rows)
    top3=sum(r["expected"] in r["ranked"] for r in rows)
    right=sum(r["proposed"]==r["expected"] for r in accepted)
    def rate(n,d):
        return round(n/d,5) if d else None
    errors=Counter(r["expected"] for r in rows if r["ranked"][:1]!=[r["expected"]])
    return dict(total=total,top1=top1,top3=top3,top1_rate=rate(top1,total),top3_rate=rate(top3,total),
                automatic_candidates=len(accepted),correct_candidates=right,
                precision=rate(right,len(accepted)),coverage=rate(len(accepted),total),
                abstention=rate(total-len(accepted),total),errors_by_category=dict(errors),
                manual_decisions=len(manual),
                correction_rate=rate(sum(r["manual"]!=r["proposed"] for r in manual),len(manual)))


def _holdout_photos(test, catalog):
    """Count each decoded photograph once, including for the second OCR vote."""
    unique = {}
    for row,vector,thumb in _features(test,catalog):
        pixel = row["pixel_sha256"]
        if pixel not in unique:
            unique[pixel] = (row,vector,thumb)
            continue
        first = unique[pixel][0]
        if any(first[k]!=row[k] for k in ("sku","family","category")):
            raise ValueError("留出集同一像素图跨 SKU、实物族或品类，请先核对。")
        for field in ("source","usage","base_case","manual_category","title","ocr"):
            if field in row and first.setdefault(field,row[field])!=row[field]:
                raise ValueError("留出集同一像素图记录不一致，请核对 "+field)
    return unique.values()


def evaluate(references=None, test=None):
    catalog=read(ROOT/"catalog.json")
    terms=read(ROOT/"label-terms.json")
    base=builtin()
    expanded=expand(base,references,catalog) if references else base
    cases=defaultdict(list)
    public_demo = test is None
    if public_demo:
        test = ROOT / "reference-demo.json"
    for row,v,t in _holdout_photos(test,catalog):
        cases[row["family"]].append((row,v,t))
    if references and references.is_file():
        references=references.parent
    owners={r["sku"]:r["family"] for r,_,_ in _load(references,catalog)} if references else {}
    modes={"baseline":[],"expanded":[],"with_text":[]}
    assigned={}
    for family, group in cases.items():
        expected={r["category"] for r,_,_ in group}
        if len(expected)!=1:
            raise ValueError("一个实物族包含多个品类。")
        exclude={family,"merchant/"+family}
        features=[]
        words=defaultdict(list)
        titles=[]
        manual=set()
        for row,v,t in group:
            if "sku" in row:
                sku=row["sku"]
                if assigned.setdefault(sku,family)!=family:
                    raise ValueError("留出集同一 SKU 出现在多个族。")
                if sku in owners:
                    exclude.add("merchant/"+owners[sku])
            if row.get("base_case"):
                exclude.add(row["base_case"])
            if row.get("manual_category"):
                manual.add(row["manual_category"])
            if row.get("title"):
                titles.append(row["title"])
            if row.get("ocr"):
                for k,line in matches(row["ocr"].splitlines(),catalog,terms).items():
                    words[k].append(dict(photo=row["pixel_sha256"],line=line))
            features.append((v,t,row))
        if len(manual)>1:
            raise ValueError("同一族人工复核记录不一致。")
        for key,db in (("baseline",base),("expanded",expanded),("with_text",expanded)):
            removed=set(exclude)
            ranked,reason=suggest(features,_isolated(db,features,removed),catalog)
            ranks=[r["category"] for r in ranked]
            proposal=ranks[0] if reason else None
            if key=="with_text" and (titles or words):
                proposal,reason,lexical=category_decision(ranked,reason,words,titles,catalog,terms)
                hints=set(lexical)|set(words)
                if len(hints)==1 and (not ranks or not ranked[0] or not proposal or proposal in hints):
                    category=next(iter(hints))
                    if not reason or "冲突" not in reason:
                        ranks=([category]+[x for x in ranks if x!=category])[:3]
            modes[key].append(dict(family=family,expected=next(iter(expected)),ranked=ranks,
                                   proposed=proposal,reason=reason,manual=next(iter(manual),None),
                                   excluded_cases=sorted(set(db["cases"])&removed)))
    limits = ("内置两张公有领域演示照分属两个品类，按族隔离后没有同类图可供匹配。结果仅用于验证隔离机制。" if public_demo
              else "请标记实物族、同物变体及内置重合案例。近似筛查无法排除全部裁切和跨商家同物。")
    return dict(sample="public_demo_isolation_check" if public_demo else "merchant_family_holdout",
                limitations=limits,
                model="未启用外部视觉模型",modes={k:dict(metrics=_metrics(rows),rows=rows) for k,rows in modes.items()})


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    commands=cli.add_subparsers(dest="action",required=True)
    register_cmd=commands.add_parser("register")
    for name in ("manifest","out","previous"):
        register_cmd.add_argument("--"+name,required=name!="previous",type=Path)
    eval_cmd=commands.add_parser("evaluate")
    eval_cmd.add_argument("--references", type=Path, help="增量库目录")
    eval_cmd.add_argument("--test", type=Path, help="自有留出清单。省略时仅检查公开示例的隔离机制。")
    eval_cmd.add_argument("--out", type=Path, required=True, help="新的评估报告路径")
    args=cli.parse_args()
    if args.action=="register":
        print(json.dumps(register(args.manifest,args.out,args.previous),ensure_ascii=False))
    else:
        if args.out.exists():
            raise ValueError("请使用新文件名。")
        report=evaluate(args.references,args.test)
        write(args.out,report)
        if args.test is None:
            print(report["limitations"])
        print(json.dumps({k:item["metrics"] for k,item in report["modes"].items()},ensure_ascii=False))


if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError) as exc:
        raise SystemExit(str(exc))
