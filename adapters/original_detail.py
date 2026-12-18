"""Take a factual close-up from the seller's original in normalised, oriented coordinates."""
from PIL import Image
from photo_io import photo_rgb

CAPABILITIES = {"source_detail"}

def generate(task, source, target):
    box = task.get("crop")
    if not box or len(box) != 4 or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1):
        raise ValueError("细节图需要在商品卡 crops.detail 中提供原图归一化范围 [左, 上, 右, 下]。")
    with Image.open(source) as input_image:
        original = photo_rgb(input_image)
        left, top, right, bottom = (f * original.size[i % 2] for i, f in enumerate(box))
        ratio = task["size"][0] / task["size"][1]
        width = max(right-left, (bottom-top)*ratio)
        height = width / ratio
        if width > original.width+0.5 or height > original.height+0.5:
            raise ValueError("指定局部无法完整纳入目标画幅，请调整取景区。")
        x = max(0, min(original.width-width, (left+right-width)/2))
        y = max(0, min(original.height-height, (top+bottom-height)/2))
        original.crop((round(x),round(y),round(x+width),round(y+height))).save(target, "PNG")
    return "generated"
