from PIL import Image, ImageOps


def photo_rgb(image):
    """Orient the photograph and composite transparency on the delivery canvas."""
    image.load()
    # Avoid a full-size copy of an already oriented source.
    oriented = ImageOps.exif_transpose(image) if image.getexif().get(274,1) in range(2,9) else image
    if "A" in oriented.getbands() or "transparency" in oriented.info:
        rgba = oriented if oriented.mode == "RGBA" else oriented.convert("RGBA")
        # With an opaque white background the RGBA mask uses the same alpha
        # rounding as source-over, with only the RGB output buffer allocated.
        white = Image.new("RGB", rgba.size, "white")
        white.paste(rgba, mask=rgba)
        return white
    return oriented.convert("RGB")
