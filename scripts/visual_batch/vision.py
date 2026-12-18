"""Local reference-based classification and factual photo crops (NumPy and Pillow)."""
from collections import defaultdict
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter, ImageOps
from visual_review import duplicate_review
from image_quality import pixel_digest

FORMATS = {"PNG", "JPEG", "WEBP"}
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def rgb(opened):
    image = ImageOps.exif_transpose(opened)
    if "A" in image.getbands() or "transparency" in image.info:
        rgba = image.convert("RGBA")
        canvas = Image.new("RGB", image.size, "white")
        canvas.paste(rgba, mask=rgba.getchannel("A"))
        return canvas
    return image.convert("RGB")


def unit(values):
    values = np.asarray(values, dtype=np.float32).ravel()
    return values / max(float(np.linalg.norm(values)), 0.00001)


def descriptor(path):
    with Image.open(path) as opened:
        if opened.format not in FORMATS:
            raise ValueError("仅支持 JPEG、PNG、WebP 原照")
        if getattr(opened, "n_frames", 1) != 1:
            raise ValueError("多帧图片请先选择用于本款的帧。")
        image = rgb(opened)
        size = image.size
    # Estimate the backdrop independently along each row (studio gradients are common).
    proxy = image.resize((96, 96), Image.Resampling.BILINEAR)
    pixels = np.asarray(proxy, dtype=np.float32)
    edge = np.median(np.concatenate((pixels[:, :4], pixels[:, -4:]), axis=1), axis=1)
    delta = np.linalg.norm(pixels - edge[:, None], axis=2)
    mask = Image.fromarray((delta > max(24., np.percentile(delta, 73) * .4)).astype("uint8") * 255)
    mask = mask.filter(ImageFilter.MedianFilter(3))
    rows, cols = np.where(np.asarray(mask) > 0)
    if len(rows) > 80:
        left, right = np.percentile(cols, [1, 99])
        top, bottom = np.percentile(rows, [1, 99])
        bounds = (max(0, left-3)/96, max(0, top-3)/96, min(96,right+4)/96, min(96,bottom+4)/96)
    else:
        bounds = (0., 0., 1., 1.)
    crop = image.crop(tuple(round(x * size[i%2]) for i,x in enumerate(bounds)))
    thumb = ImageOps.contain(crop, (68,68), Image.Resampling.BILINEAR)
    canvas = Image.new("L", (72,72), int(np.median(edge)))
    canvas.paste(thumb.convert("L"), ((72-thumb.width)//2,(72-thumb.height)//2))
    gray = np.asarray(canvas, dtype=np.float32) / 255.
    dy, dx = np.gradient(gray)
    mag = np.hypot(dx,dy)
    bins = ((np.arctan2(dy,dx) % np.pi) * (8 / np.pi)).astype(int) % 8
    cells = []
    for y in range(0,72,12):
        for x in range(0,72,12):
            sl = np.s_[y:y+12,x:x+12]
            cells.extend(np.sqrt(np.bincount(bins[sl].ravel(), weights=mag[sl].ravel(), minlength=8)))
    mask_crop = mask.crop(tuple(round(v*96) for v in bounds))
    silhouette = ImageOps.contain(mask_crop,(24,24),Image.Resampling.BILINEAR)
    # Preserve the original image aspect after the temporary square segmentation grid.
    silhouette = silhouette.resize((max(1,round(thumb.width*24/68)),max(1,round(thumb.height*24/68))))
    tile = Image.new("L",(24,24))
    tile.paste(silhouette,((24-silhouette.width)//2,(24-silhouette.height)//2))
    hsv = np.asarray(thumb.convert("HSV"))
    color = np.concatenate([np.histogram(hsv[:,:,i],bins=12,range=(0,256))[0] for i in range(3)])
    descriptor = unit(np.concatenate((unit(cells)*.76,unit(np.asarray(tile))*.57,unit(np.sqrt(color))*.30)))
    preview = np.asarray(proxy.convert("L").resize((24,24)), dtype=np.float32)/255.
    return descriptor, preview.ravel(), dict(size=list(size), pixel_sha256=pixel_digest(image), bounds=list(bounds), contrast=float(pixels.std(axis=(0,1)).mean()))


def suggest(features, library, allowed):
    categories = library["labels"].astype(str)
    selected = np.isin(categories, list(allowed))
    if not selected.any():
        return [], None
    vectors, thumbs = library["vectors"][selected], library["thumbs"][selected]
    labels, cases = categories[selected], library["cases"][selected].astype(str)
    per_class = defaultdict(list)
    close_labels = set()
    votes = []
    for vector, thumb, metadata in features:
        if metadata["contrast"] < 4:
            continue
        sim = np.clip(vectors @ vector, 0, 1)
        raw = np.mean(np.abs(thumbs-thumb), axis=1)
        near = (raw < .021) & (sim > .985)
        close_labels.update(labels[near])
        for label in sorted(set(labels)):
            indices = np.flatnonzero(labels == label)
            by_case = sorted(((float(max(sim[i] for i in indices if cases[i]==case)), case)
                              for case in set(cases[indices])), reverse=True)
            top = by_case[:3]
            mean = sum(v for v,_ in top)/len(top)
            score = .6*top[0][0] + .4*mean
            per_class[label].append((score,top[0][1],len(by_case)))
        votes.append(str(labels[int(np.argmax(sim))]))
    rows = []
    for category, observations in per_class.items():
        score = float(np.median([x[0] for x in observations]))
        rows.append(dict(category=category, similarity=round(score,5),
                         reference=max(observations)[1], reference_skus=observations[0][2]))
    rows.sort(key=lambda x:(-x["similarity"], x["category"]))
    if not rows:
        return [],None
    winner = rows[0]
    margin = winner["similarity"] - (rows[1]["similarity"] if len(rows)>1 else 0)
    agreed = all(x==winner["category"] for x in votes)
    reason = None
    if len(close_labels)==1 and winner["category"] in close_labels and agreed:
        reason = "原照与已标注参考图高度相似"
    elif (len(rows)>1 and winner["reference_skus"]>=3 and winner["similarity"]>=.87
          and margin>=.035 and agreed and not close_labels):
        reason = "多款参考的一致外观判断"
    return rows[:3], reason


def detail_crop(path, target_size):
    # Select an interior window with image evidence; leave output review to a viewer.
    with Image.open(path) as im:
        im = rgb(im)
        w,h = im.size
        small = np.asarray(im.convert("L").resize((80,80)),dtype=np.float32)
    dy,dx = np.gradient(small)
    energy = np.hypot(dy,dx)
    ratio = target_size[0]/target_size[1]
    crop_w = min(w*.56, h*.56*ratio)
    crop_h = crop_w/ratio
    half_x,half_y = crop_w/(2*w),crop_h/(2*h)
    best = (-1.,.5,.5)
    for cy in np.linspace(max(.25,half_y),min(.75,1-half_y),7):
        for cx in np.linspace(max(.25,half_x),min(.75,1-half_x),7):
            part=energy[int((cy-half_y)*80):max(1,int((cy+half_y)*80)),int((cx-half_x)*80):max(1,int((cx+half_x)*80))]
            score = float(part.mean())/(1+abs(cx-.5)+abs(cy-.5)) if part.size else 0
            if score>best[0]:
                best=(score,cx,cy)
    _,cx,cy=best
    return [float(cx-half_x),float(cy-half_y),float(cx+half_x),float(cy+half_y)]
