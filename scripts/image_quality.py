"""Decode input once. Check usable pixels before resizing and hash the visible RGB content."""
import hashlib
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat

from photo_io import photo_rgb


def _rgb(source):
    if isinstance(source, Image.Image):
        if getattr(source, "n_frames", 1) != 1:
            raise ValueError("多帧图片请先选定静态画面。")
        source.load()
        return photo_rgb(source)
    try:
        with Image.open(Path(source)) as image:
            return _rgb(image)
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"无法完整解码图片 {Path(source).name}。") from exc


def _digest(image):
    # Include geometry, so two different views of the same flattened bytes differ.
    digest = hashlib.sha256(f"RGB:{image.width}x{image.height}:".encode("ascii"))
    for y in range(0, image.height, 256):
        digest.update(image.crop((0, y, image.width, min(y+256, image.height))).tobytes())
    return digest.hexdigest()


def pixel_digest(path_or_pil):
    return _digest(_rgb(path_or_pil))


def inspect_image(path_or_pil, target_size=None, *, crop=None, fit="exact",
                  max_upscale=1.0, aspect_tolerance=None):
    """Use oriented pixels before any enlargement. The optional crop is normalized.
    fit=contain places the image inside a box; cover fills the box by cropping.
    Clear errors block production. Contrast and edge scores are review hints only.
    """
    image = _rgb(path_or_pil)
    source_size = list(image.size)
    box = [0, 0, *source_size]
    if crop is not None:
        if (not isinstance(crop, (list, tuple)) or len(crop) != 4 or
                any(type(n) not in (float, int) for n in crop)
                or not (0 <= crop[0] < crop[2] <= 1 and 0 <= crop[1] < crop[3] <= 1)):
            raise ValueError("裁切框必须是四个有效的归一化坐标。")
        box = [round(v * n) for v,n in zip(crop, image.size*2)]
        if box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError("裁切后不足一个像素。")
        image = image.crop(box)
    width,height = image.size
    if fit not in ("exact","cover","contain"):
        raise ValueError("未知图像适配模式。")
    target = list(target_size) if target_size is not None else [width,height]
    if len(target)!=2 or any(type(n) is not int or n < 1 for n in target):
        raise ValueError("目标宽高必须是正整数。")
    w,h = target
    if aspect_tolerance is not None and abs(width*h/(height*w)-1) > aspect_tolerance:
        raise ValueError(f"画幅不同，当前 {width}×{height}，目标 {w}×{h}，请按目标构图重做。")
    scale = (min if fit=="contain" else max)(w/width,h/height)
    required = ([max(1,round(width*scale)),max(1,round(height*scale))] if fit=="contain"
                else [w,h])
    if max_upscale is not None and scale > max_upscale:
        raise ValueError(f"有效像素不足，当前 {width}×{height}，显示区域需要 "
                         f"{required[0]}×{required[1]}，请补充高分辨率原照。")
    warnings = []
    if scale > 1:
        warnings.append(f"原区域 {width}×{height}，需放大 {scale:.2f} 倍，限审阅用途。")
    sample = image.convert("L")
    sample.thumbnail((384,384),Image.Resampling.LANCZOS)
    contrast = ImageStat.Stat(sample).stddev[0]
    edge = None
    if min(sample.size)>4:
        edge = ImageStat.Stat(sample.filter(ImageFilter.FIND_EDGES).crop(
            (1,1,sample.width-1,sample.height-1))).mean[0]
    if contrast < 4:
        warnings.append("明暗差异过小，请核对主体轮廓和曝光。")
    elif edge is not None and edge < 2:
        warnings.append("边缘响应较弱，请查看原尺寸细节并核对清晰度。")
    return dict(pixel_sha256=_digest(image),source_size=source_size,effective_size=[width,height],
                box=box,required_size=required,target_size=target,fit=fit,upscale=round(scale,6),
                contrast=round(contrast,3),edge=None if edge is None else round(edge,3),
                warnings=warnings)
