"""Use the actual photographic view. Preserve all edges, adding only canvas where needed."""
from PIL import Image, ImageOps
from photo_io import photo_rgb

CAPABILITIES = {"source_framing"}

def generate(task, source, target):
    with Image.open(source) as source_image:
        photo = photo_rgb(source_image)
        size = tuple(task["size"])
        fitted = ImageOps.contain(photo, size, method=Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", size, "white")
        canvas.paste(fitted, ((size[0] - fitted.width)//2, (size[1] - fitted.height)//2))
        canvas.save(target, "PNG")
    return "generated"
