"""Freeze source photos and create a per-SKU category review."""
import csv
import hashlib
import json
import re
import shutil
import tempfile
import uuid
from collections import defaultdict
from pathlib import Path
import numpy as np
from PIL import Image
from vision import EXTENSIONS, descriptor, suggest, duplicate_review
from label_text import matches, read_labels, category_decision

ROOT = Path(__file__).resolve().parent
OTHER_PHOTOS = {".heic",".heif",".avif",".tif",".tiff",".bmp",".dng",".cr2",".nef",".arw",".gif"}
SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}\Z")
RESERVED = {"CON","AUX","NUL","PRN", *("COM"+str(i) for i in range(1,10)), *("LPT"+str(i) for i in range(1,10))}
VIEWS = {"hero":"hero","front":"hero","正面":"hero","主图":"hero","detail":"detail","细节":"detail",
         "angle":"angle","back":"angle","背面":"angle","侧面":"angle"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(path)


def sha(path):
    h=hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1048576), b""):
            h.update(chunk)
    return h.hexdigest()


def machine_id(label):
    if SAFE.fullmatch(label) and label.upper() not in RESERVED:
        return label
    return "SKU-"+hashlib.sha256(label.encode("utf-8")).hexdigest()[:16]


def read_mapping(path):
    if not path:
        return {}
    with path.open(encoding="utf-8-sig",newline="") as stream:
        rows=csv.DictReader(stream)
        if (not {"file","sku"} <= set(rows.fieldnames or []) or len(rows.fieldnames)!=len(set(rows.fieldnames))):
            raise ValueError("CSV 需要 file、sku 两列，可选 view。")
        result={}
        for row in rows:
            if not row.get("file") or not row.get("sku") or None in row:
                raise ValueError("分组清单缺少路径或 SKU，或表头不匹配。")
            name=row["file"].replace("\\","/").strip()
            view=(row.get("view") or "").strip().lower()
            if not row["sku"].strip() or name in result or (view and view not in VIEWS):
                raise ValueError("分组清单中有空 SKU、重复路径或未知视角："+name)
            result[name]=(row["sku"].strip(),VIEWS.get(view,""),(row.get("title") or "").strip())
        return result


def group_photo(rel, mapping):
    name=rel.as_posix()
    parts=rel.stem.split("__")
    hint=parts[-1].casefold()
    view=VIEWS.get(hint,"")
    if name in mapping:
        label,declared=mapping[name][:2]
        return label,declared or view,"清单"
    if len(rel.parts)>1:
        return rel.parts[0],view,"SKU 目录"
    if len(parts)==2 and view and parts[0]:
        return parts[0],view,"SKU 文件名前缀"
    return rel.stem+"-"+hashlib.sha256(name.encode()).hexdigest()[:8],view,"散图待归组"


def references(custom, catalog):
    with np.load(ROOT/"visual-index.npz", allow_pickle=False) as z:
        db={key:z[key] for key in z.files}
    if custom:
        if custom.is_file() or (custom/"reference-index.json").is_file():
            from references_v15 import expand
            return expand(db, custom, catalog)
        if not custom.is_dir():
            raise ValueError("找不到参考库目录。")
        added=[]
        for f in sorted(custom.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in EXTENSIONS:
                continue
            parts=f.relative_to(custom).parts
            if len(parts)!=3 or parts[0] not in catalog:
                raise ValueError("参考库应为 已定义的品类编号/参考款号/图片："+str(f))
            v,t,_=descriptor(f)
            added.append((parts[0],"merchant/"+parts[1],v,t))
        if not added:
            raise ValueError("自有参考库没有可用图片。")
        for key,items in zip(("labels","cases","vectors","thumbs"), zip(*added)):
            db[key]=np.concatenate((db[key],np.asarray(items)),axis=0)
    return db


def validate_category_ids(catalog):
    """Prevent different interpretations of an ID in intake, review and composition."""
    seen={}
    for key in catalog:
        previous=seen.setdefault(key.casefold(),key)
        if previous!=key:
            raise ValueError(f"品类编号 {previous} 和 {key} 仅大小写不同，请改用唯一编号后重新扫描。")


def _merge_view(photo,view,path,conflicts):
    if view and photo["view"] and view!=photo["view"]:
        conflicts.append(f"{path} 与 {photo['original']} 像素相同但视角标注冲突，请核对主原照与细节。")
    elif view:
        photo["view"]=view


def scan(args):
    source=args.photos.resolve()
    dest=args.batch.resolve()
    if not source.is_dir() or dest.exists() or source in dest.parents:
        raise ValueError("选择原照目录，并在其外指定新的批次目录。")
    catalog=read(ROOT/"catalog.json")
    if args.taxonomy:
        for k,v in read(args.taxonomy).items():
            if not SAFE.fullmatch(k) or not isinstance(v,str) or not v.strip() or k in catalog and v!=catalog[k]:
                raise ValueError("新增品类需使用唯一编号与非空名称。")
            catalog[k]=v
        validate_category_ids(catalog)
    allowed={k.strip() for k in args.categories.split(",")} if args.categories else set(catalog)
    if not allowed <= set(catalog):
        raise ValueError("包含未知品类编号。")
    library=references(args.references,catalog)
    mapping=read_mapping(args.mapping)
    files=sorted((p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS|OTHER_PHOTOS),key=lambda p:p.as_posix().casefold())
    if not files or set(mapping)-{p.relative_to(source).as_posix() for p in files}:
        raise ValueError("没有可用原照，或分组清单含不存在的图片。")
    groups=defaultdict(list)
    owners={}
    conflicts=defaultdict(list)
    titles=defaultdict(set)
    for path in files:
        rel=path.relative_to(source)
        if source not in path.resolve().parents:
            raise ValueError("原照链接指向了所选目录以外："+str(rel))
        label,view,reason=group_photo(rel,mapping)
        sku=machine_id(label)
        if owners.setdefault(sku.casefold(),label)!=label:
            raise ValueError("两个 SKU 的目录标识冲突，请用 CSV 指定不同编号。")
        groups[sku].append((path,view,reason))
        if reason=="清单":
            title = mapping[rel.as_posix()][2]
            if title:
                titles[sku].add(title)
            original,_,source_type=group_photo(rel,{})
            if source_type!="散图待归组" and original != label:
                conflicts[sku].append(f"{rel.as_posix()} 的 {source_type} 与清单不同")
        if (len(rel.parts)>1 and "__" in path.stem and path.stem.split("__")[-1].casefold() in VIEWS
                and path.stem.split("__",1)[0]!=label):
            conflicts[sku].append(f"{rel.as_posix()} 的文件名前缀与目录不一致")
    ocr,ocr_engine=read_labels(files,args.ocr)
    terms=read(ROOT/"label-terms.json")
    for key in set(catalog)-set(terms):
        terms[key]=[catalog[key]]
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        batch=Path(temp)/"batch";batch.mkdir()
        skus={}; review={}; common=defaultdict(set)
        for sku, items in groups.items():
            photos=[]; rejected=[]; features=[]; duplicates=[]; digests={}; pixels={}
            reason=items[0][2]
            for i,(path,view,_) in enumerate(items,1):
                rel=path.relative_to(source).as_posix()
                key=f"{i:04d}"
                stored=Path("sources")/sku/(key+path.suffix.lower())
                (batch/stored).parent.mkdir(exist_ok=True,parents=True)
                try:
                    shutil.copyfile(path,batch/stored)
                    checksum=sha(batch/stored)
                    if checksum in digests:
                        duplicates.append(dict(file=rel,identical_to=digests[checksum]))
                        match=next(p for p in photos if p["id"]==digests[checksum])
                        _merge_view(match,view,rel,conflicts[sku])
                        (batch/stored).unlink()
                        continue
                    work_photo=stored
                    if path.suffix.lower() in OTHER_PHOTOS:
                        from vision import rgb
                        with Image.open(batch/stored) as opened:
                            if getattr(opened,"n_frames",1)!=1:
                                raise ValueError("多帧图片请先选择用于本款的帧。")
                            normalized=rgb(opened)
                        work_photo=Path("normalized")/sku/(key+".png")
                        (batch/work_photo).parent.mkdir(parents=True,exist_ok=True)
                        normalized.save(batch/work_photo)
                    vec,thumb,meta=descriptor(batch/work_photo)
                    pixel_hash=meta["pixel_sha256"]
                    common[pixel_hash].add(sku)
                    if pixel_hash in pixels:
                        duplicates.append(dict(file=rel,identical_to=pixels[pixel_hash],match="same_rgb_pixels",
                                               original_path=stored.as_posix(),original_sha256=checksum))
                        match=next(p for p in photos if p["id"]==pixels[pixel_hash])
                        _merge_view(match,view,rel,conflicts[sku])
                        continue
                    pixels[pixel_hash]=key
                except (OSError,ValueError,Image.DecompressionBombError) as err:
                    rejected.append(dict(file=rel,reason=str(err).replace(str(batch/stored),rel)))
                    continue
                digests[checksum]=key
                features.append((vec,thumb,meta))
                photos.append(dict(id=key,original=rel,view=view,pixel_sha256=pixel_hash,path=work_photo.as_posix(),sha256=sha(batch/work_photo),
                                   original_path=stored.as_posix(),original_sha256=checksum,size=meta["size"]))
            # Labeled detail crops provide poor evidence about the whole article.
            whole=[f for f,p in zip(features,photos) if p["view"]!="detail"]
            ranking,auto=suggest(whole or features,library,allowed)
            words={}
            for photo in photos:
                for key,line in matches(ocr.get(source/photo["original"],[]),catalog,terms).items():
                    words.setdefault(key,[]).append({"photo":photo["id"],"line":line})
            visual_reason=auto
            # Candidate restrictions cannot erase contrary evidence from the original title or package.
            auto_key,auto,title_evidence=category_decision(ranking,visual_reason,words,sorted(titles[sku]),
                                                         catalog,terms)
            outside=(set(title_evidence)|set(words))-allowed
            if outside:
                auto_key=None
                auto="品名或包装与经营范围冲突，请核对 " + "、".join(sorted(outside))
            if len(titles[sku])>1:
                conflicts[sku].append("同一款的清单内有多个商品标题")
            if photos and not whole and auto_key:
                auto_key=None
                auto="只有细节照片，品类候选需对照整件核实"
            # A detail can raise a doubt about ownership, never pick the
            # category for the whole item. Check outside the operating range too.
            if whole and auto_key:
                for feature,photo in zip(features,photos):
                    if photo["view"]!="detail":
                        continue
                    hints,_=suggest([feature],library,catalog)
                    if hints and hints[0]["category"]!=auto_key:
                        alternate=hints[0]["category"]
                        conflicts[sku].append(f"{photo['original']} 的细节候选 {alternate} 与整件 {auto_key} 不同，请看图核对同款归属")
            if conflicts[sku] or reason=="散图待归组":
                auto_key=None
                auto="请先确认归组。" + "。".join(conflicts[sku])
            comparison=None
            similar=[]
            if len(photos)>1:
                comparison=Path("similarity")/(sku+".html")
                (batch/comparison).parent.mkdir(exist_ok=True)
                similar=duplicate_review([(p["id"],batch/p["path"]) for p in photos],batch/comparison)
                if similar:
                    auto=(auto or "品类待核")+"。有近似视角，请查看 "+comparison.as_posix()
            hero=next((p["id"] for p in photos if p["view"]=="hero"),None)
            if not hero and photos:
                candidates=[p for p in photos if not p["view"]]
                if candidates:
                    hero=max(candidates,key=lambda x:x["size"][0]*x["size"][1])["id"]
                else:
                    auto=(auto.rstrip("。")+"。" if auto else "")+"缺整件正面原照，请补拍或看图后明确选定可用的主原照。"
            original_titles={p.relative_to(source).as_posix():mapping[p.relative_to(source).as_posix()][2]
                             for p,_,kind in items if kind=="清单"}
            skus[sku]=dict(label=owners[sku.casefold()],grouping=reason,photos=photos,duplicates=duplicates,
                           unreadable=rejected,candidates=ranking,auto_category=auto_key,demo_only=bool(args.demo),
                           decision_reason=auto,label_evidence=words,shared_with=[],title_evidence=title_evidence,
                           titles=sorted(titles[sku]),file_titles=original_titles,grouping_conflicts=conflicts[sku],
                           similar_pairs=similar,similarity_report=comparison.as_posix() if comparison else None)
            # Keep new reference results as proposals until a merchant verifies them.
            suggested = "" if args.references else skus[sku]["auto_category"] or ""
            if args.references and auto_key:
                skus[sku]["decision_reason"]=(auto or "")+"。新增库候选 "+auto_key+"，请人工选定品类。"
            review[sku]=dict(category=suggested,group_confirmed=reason!="散图待归组" and not conflicts[sku],
                             ignore_unreadable=False,hero=hero,angle=next((p["id"] for p in photos if p["view"]=="angle"),None),
                             detail=next((p["id"] for p in photos if p["view"]=="detail"),None),
                             crop=None,name=next(iter(titles[sku])) if len(titles[sku])==1 else "",locked_features=[],demo_only=bool(args.demo))
        for members in common.values():
            if len(members)>1:
                for sku in members:
                    skus[sku]["shared_with"]=sorted(set(skus[sku]["shared_with"]) | (members-{sku}))
                    review[sku]["group_confirmed"]=False
                    review[sku]["category"]=""
                    skus[sku]["auto_category"]=None
                    skus[sku]["decision_reason"]="多个 SKU 使用同一像素图，请核对归属再确认品类。"
        write(batch/"batch.json",dict(version=1,batch_id=uuid.uuid4().hex,demo_only=bool(args.demo),ocr=ocr_engine,platforms=args.platforms,allowed_categories={k:catalog[k] for k in sorted(allowed)},skus=skus))
        from review_binding import bind_reviews
        bind_reviews(read(batch/"batch.json"), review)
        write(batch/"review-original.json",review)
        write(batch/"review.json",review)
        batch.rename(dest)
    return dest
