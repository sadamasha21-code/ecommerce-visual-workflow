"""Local, advisory visual comparison. Exact grouping is enforced separately."""
import base64
from html import escape
from io import BytesIO
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageOps, ImageStat

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from photo_io import photo_rgb


def _views(source):
    if isinstance(source, Image.Image):
        img = photo_rgb(source)
    else:
        with Image.open(source) as opened:
            img = photo_rgb(opened)
    preview = ImageOps.contain(img, (300, 240), Image.Resampling.LANCZOS)
    full = preview.resize((48, 48), Image.Resampling.LANCZOS)
    # Compare both complete field and subject region after probable plain border trim.
    delta = ImageChops.difference(full, Image.new("RGB", full.size, full.getpixel((0, 0))))
    bounds = delta.convert("L").point(lambda v: 255 if v > 22 else 0).getbbox()
    if not bounds or min(bounds[2] - bounds[0], bounds[3] - bounds[1]) < 8:
        bounds = (0, 0, 48, 48)
    aligned = full.crop(bounds).resize(full.size, Image.Resampling.BILINEAR)
    return preview, full, aligned, bounds


def _small_img(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return '<img alt="局部预览" src="data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode() + '">'


def duplicate_review(items, out=None):
    """Compare (slot_id, file or PIL image) pairs. Optional standalone HTML is local only."""
    views = [(str(key), *_views(path)) for key, path in items]
    findings, panels = [], []
    for i, (key, img, whole, obj, bounds) in enumerate(views):
        for other, img2, whole2, obj2, bounds2 in views[i+1:]:
            candidates = []
            for a, b, kind in ((whole, whole2, "full"), (obj, obj2, "aligned")):
                delta = ImageChops.difference(a, b)
                mean = sum(ImageStat.Stat(delta).mean) / (3 * 255)
                similar = delta.convert("L").point(lambda v: 255 if v <= 16 else 0)
                fraction = ImageStat.Stat(similar).mean[0] / 255
                candidates.append((mean, fraction, similar, kind))
            mean, fraction, mask, kind = min(candidates, key=lambda x: x[0])
            if mean > .045 or fraction < .78:
                continue
            findings.append(dict(left=key, right=other, comparison=kind, mean_difference=round(mean, 5),
                                 similar_fraction=round(fraction, 4), decision="needs_visual_review"))
            if out is not None:
                overlay = Image.composite(Image.new("RGB", mask.size, "#207168"),
                                          Image.new("RGB", mask.size, "#fee1b4"), mask)
                panels.append(f"<section><h2>{escape(key)} / {escape(other)}</h2>"
                              f"<p>相似像素 {fraction:.1%} · {'全幅' if kind == 'full' else '估计主体区域'}比较</p>"
                              + _small_img(img) + _small_img(img2)
                              + _small_img(overlay.resize((180,180),Image.Resampling.NEAREST)) + "</section>")
    if out is not None:
        page = ('<!doctype html><html lang="zh"><meta charset="utf-8"><title>图位相似度复核</title>'
                '<style>body{max-width:960px;font:16px/1.5 system-ui;margin:auto;padding:18px;color:#142e32}'
                'img{max-width:31%;margin-right:2%;vertical-align:middle}section{border-top:1px solid #bbc;padding:12px 0}</style>'
                '<h1>图位相似度复核</h1><p>前两张为图位预览，右图绿色代表缩略图中灰度差较小的区域，浅橙色代表差异。'
                '背景也计入面积。请检查视角、部件与色号后判断，系统不会自动删图或拒绝近似视角。</p>'
                + ("".join(panels) or "<p>未发现超过提示阈值的相似图对。</p>") + "</html>")
        Path(out).write_text(page, encoding="utf8")
    return findings

def evaluate_pairs(manifest):
    """Count confirmed duplicate hints and missed pairs. The input must include negative controls."""
    import json
    rows=json.loads(manifest.read_text(encoding="utf-8-sig"))
    if not isinstance(rows,list) or not rows:
        raise ValueError("请提供非空复核样本数组，包括正常角度。")
    results=[]
    for row in rows:
        if not isinstance(row,dict) or type(row.get("same_view")) is not bool:
            raise ValueError("same_view 需要复核后的布尔值。")
        assets=[(key,manifest.parent / row[key]) for key in ("left","right")]
        flagged=bool(duplicate_review(assets))
        results.append(dict(left=row["left"],right=row["right"],same_view=row["same_view"],flagged=flagged))
    correct=sum(row["flagged"] and row["same_view"] for row in results)
    false_positive=sum(row["flagged"] and not row["same_view"] for row in results)
    missed=sum(not row["flagged"] and row["same_view"] for row in results)
    flagged=correct+false_positive
    return dict(total=len(results),flagged=flagged,confirmed=correct,
                precision=round(correct/flagged,4) if flagged else None,
                missed_duplicates=missed,normal_views_flagged=false_positive,
                blocked_by_similarity=0,rows=results)


if __name__=="__main__":
    import argparse
    import json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    args=parser.parse_args()
    try:
        report=evaluate_pairs(args.pairs)
        with args.out.open("x",encoding="utf8") as stream:
            json.dump(report,stream,ensure_ascii=False,indent=2)
    except (ValueError,OSError,TypeError,KeyError) as error:
        raise SystemExit(str(error))
