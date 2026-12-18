"""Synthetic files for temporary offline placement tests. No real product or measurements."""
import argparse
import json
import os
import tempfile
from pathlib import Path

from composition_engine import CONFIG, build
from intake import ROOT, read, sha, write

CODES = ["wechat-shop","xiaohongshu","taobao","tmall","jd","pinduoduo","temu","shopee","lazada","ozon"]
SKU = "SYNTHETIC-01"
GALLERY = {"wechat-shop":"T16","xiaohongshu":"T09","taobao":"T16","tmall":"T09","jd":"T16",
           "pinduoduo":"T09","temu":"T14","shopee":"T09","lazada":"T16","ozon":"T06"}


def briefs(dest):
    # Simple geometry only. Files live in the TemporaryDirectory used by the test.
    from PIL import Image, ImageDraw
    folder=dest.parent/"input"
    folder.mkdir()
    for i,name in enumerate(("front","rear","corner","seam","dimensions")):
        im=Image.new("RGB",(1800,1800),"white")
        draw=ImageDraw.Draw(im)
        for n in range(8):
            a,b=120+n*58,160+n*82
            draw.rectangle((a,b,1680-n*82,1580-n*61),fill=((i*31+n*17)%200,50+i*32,30+n*25))
        im.save(folder/(name+".jpg"))
    def item(tag,file,flags=(),crop=None,labels=None):
        row=dict(tag=tag,sku=SKU,file=os.path.relpath(folder/file,dest/"分镜").replace(os.sep,"/"),
                 verified=["clean_photo",*flags])
        if crop:row["crop"]=crop
        if labels:row["captions"]={"zh-CN":labels[0],"en-SG":labels[1],"en-US":labels[1],"ru-RU":labels[2]}
        return row
    assets=[item("whole","front.jpg",["front_visible","white_background","neutral_background","empty_edges"]),
            item("angle","rear.jpg"),item("scene","corner.jpg"),
            item("detail","seam.jpg",labels=["软垫包边","Cushion edge","Кант"]),
            item("detail","front.jpg",crop=[.13,.37,.35,.65],labels=["扶手","Armrest","Подлокотник"]),
            item("detail","rear.jpg",crop=[.45,.16,.85,.43],labels=["背架","Back frame","Каркас"]),
            {**item("dimension","dimensions.jpg"),"asset_id":"dimensions-us","unit_checked_for":["US"]}]
    for site in CODES:
        profile=read(CONFIG/"platforms"/(site+".json"))
        tasks=[("01-首图","hero","T07"),("02-附图","gallery",GALLERY[site])]
        if site in ("wechat-shop","xiaohongshu"):
            tasks.append(("03-附图","gallery","T09" if site=="wechat-shop" else "T16"))
        tasks.append(("04-内容封面","content_cover","T17" if site in ("xiaohongshu","tmall") else "T08"))
        if site=="tmall":
            tasks=[("01-首图","hero","T07"),("02-附图","gallery","T16"),
                   ("03-靠背包边","gallery","T09"),("04-弯木扶手","gallery","T09"),
                   ("05-背架横撑","gallery","T09"),("06-直播竖封","content_cover","T17"),
                   ("07-直播横封","content_cover","T18")]
        for name,slot,prefer in tasks:
            brief=dict(sku=SKU,category="L02",platform=site,market=profile["regions"][0],slot=slot,
                       goal={"hero":"识别","gallery":"结构细节","content_cover":"内容选题"}[slot],
                       assets=assets,prefer=prefer,demo_only=True)
            if prefer=="T14":
                brief["facts"]={"measured":dict(sku=SKU,market="US",asset_id="dimensions-us",status="confirmed",
                                                source="测试尺寸图，人工构造，仅用于离线程序验证。")}
            brief["headlines"]={"zh-CN":{"wechat-shop":"从背面看这把椅子","taobao":"窗边的扶手椅","xiaohongshu":"一把椅子的背面与包边"}.get(site,"椅背与扶手"),"en-SG":"A closer look at the chair"}
            if site=="tmall" and slot=="content_cover":
                brief.update(content_entry="live_preview",cover_format="landscape" if prefer=="T18" else "portrait")
            if site=="lazada" and slot=="content_cover":
                brief["content_entry"]="feed_post_image"
            if site=="tmall" and name in ("04-弯木扶手","05-背架横撑"):
                file,region=("front.jpg",[.10,.44,.38,.66]) if name=="04-弯木扶手" else ("rear.jpg",[.55,.13,.88,.32])
                brief["assets"]=[a for a in assets if a["tag"]!="detail"]+[item("detail",file,crop=region)]
            yield site+"-"+name,brief


def audit(rows,profiles):
    summaries=[]
    for code in CODES:
        jobs=[r for r in rows if r["platform"]==code]
        gallery=[r for r in jobs if r["slot"] in ("hero","gallery") and r["status"]=="review_draft"]
        profile=profiles[code]
        limits=profile.get("gallery_set",{})
        outputs={r["sha256"] for r in gallery}
        sources={p["sha256"] for r in gallery for p in r["panels"]}
        distinct=len(outputs)==len(gallery)
        count_ok=(limits.get("min",0)<=len(gallery)<=limits.get("max",999)) if limits else None
        summaries.append(dict(platform=code,images=len(gallery),different_files=len(outputs),
                              source_photos=len(sources),minimum=limits.get("min"),maximum=limits.get("max"),
                              count_ok=count_ok,distinct=distinct))
        if not distinct or count_ok is False:
            raise ValueError(code+"：商品图数量或重复检查失败。")
    return summaries


def rerun(dest):
    if dest.exists():
        raise ValueError("选择新的输出目录。")
    dest.parent.mkdir(exist_ok=True,parents=True)
    rows=[]
    profiles={s:read(CONFIG/"platforms"/(s+".json")) for s in CODES}
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        staging=Path(temp)/"batch"
        # The briefs remain portable after the atomic directory rename.
        for name,brief in briefs(dest):
            path=staging/"分镜"/(name+".json")
            write(path,brief)
            runtime=dict(brief,assets=[{**a,"file":str((dest/"分镜"/a["file"]).resolve())} for a in brief["assets"]])
            work=Path(temp)/"resolved.json";write(work,runtime)
            out=staging/"出图"/name
            result=build(work,out)
            for panel in result.get("panels",[]):
                panel["source"]=os.path.relpath(panel["source"],dest/"分镜").replace(os.sep,"/")
            write(out/"decision.json",result)
            rows.append(dict(id=name,platform=brief["platform"],slot=brief["slot"],market=brief["market"],
                             status=result["status"],name=result.get("name"),selected=result.get("selected"),
                             size=result.get("size"),evidence=result["evidence"],sources=result["sources"],
                             panels=result.get("panels",[]),sha256=result.get("preview_sha256")))
        write(staging/"测试记录.json",dict(sku=SKU,rows=rows,gallery_audit=audit(rows,profiles)))
        staging.rename(dest)
    return rows
