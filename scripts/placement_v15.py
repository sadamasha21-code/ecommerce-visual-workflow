"""Offline layouts and generation channel preflight. No external calls in this module."""
import math
import re
from pathlib import Path
from PIL import Image, ImageOps
from claim_checks import visible_text, scan_copy
from image_quality import inspect_image
from composition_engine import versions, fit_whole

LAYOUTS = {
    'T15': ('verified-label', ['label'], '完整正面标签实拍，白底原照排版，禁止重绘包装。'),
    'T17': ('live-portrait', ['scene','detail'], '同款场景与实拍局部上下排版，无新增标题。'),
    'T18': ('live-landscape', ['whole','detail'], '同款整体与实拍局部左右排版，无新增文字。'),
}


def local_case(request, rule):
    for code, (key, roles, text) in LAYOUTS.items():
        if rule.get('allowed') != [code]:
            continue
        if (code == 'T15' and request['slot'] == 'hero') or (
                code != 'T15' and request['slot'] == 'content_cover' and rule.get('entry') == 'live_preview'):
            return dict(id=key, slots=[request['slot']], composition_ids=[code], has_text=False,
                        requirements=['product_identity','product_reference'], roles=roles, instruction=text)
    return None


def assign_panels(case, assets):
    chosen = []
    for role in case['roles']:
        options = [a for a in assets if a['role'] == role and 'clean_photo' in a['verified']]
        if role == 'label':
            options = [a for a in options if 'front_visible' in a['verified']]
        if len(options) != 1:
            return [], '请指定唯一的同款 '+role+' 实拍图，核对 clean_photo，标签图同时需 front_visible。'
        chosen.append(options[0])
    if len({a['sha256'] for a in chosen}) != len(chosen):
        return [], '整体和细节需要独立、可区分的图源。'
    return chosen, None


def compose_photos(run, task, dest):
    size = tuple(task['specification']['size'])
    canvas = Image.new('RGB', size, 'white')
    used = set()
    for item, path in zip(task['panels'], task['source_assets']):
        x,y,w,h = [round(v*size[i%2]/100) for i,v in enumerate(item['box'])]
        quality = inspect_image(run/path, (w,h), fit='contain')
        if quality['pixel_sha256'] in used:
            raise ValueError('拼版素材像素重复。')
        used.add(quality['pixel_sha256'])
        with Image.open(run/path) as source:
            oriented = ImageOps.exif_transpose(source).convert('RGBA')
            bg = Image.new('RGB', oriented.size, 'white')
            bg.paste(oriented, mask=oriented.getchannel('A'))
            canvas.paste(fit_whole(bg, (w,h), False), (x,y))
    dest.parent.mkdir(parents=True,exist_ok=True)
    canvas.save(dest, 'PNG')


def ratio_of(size):
    x,y = size
    d = math.gcd(x,y)
    return f'{x//d}:{y//d}'


def preflight(task, channel):
    size = task['specification']['size']
    ratio = ratio_of(size)
    count = len(task['source_assets'])
    if not 1 <= count <= (10 if channel == 'dreamina' else 1):
        raise ValueError('该通道的参考图数量不匹配，请明确选择主参考或切换已授权通道。')
    supported = {'1:1','3:4','16:9','4:3','9:16','2:3','3:2','21:9'}
    if channel == 'apiz':
        supported.update({'4:5','5:4','2:1','1:2','9:21'})
    result = dict(channel=channel, target=size, size=ratio, crop=None,
                  resolution_check='实际输出必须满足目标有效像素，回传时再次校验')
    if ratio in supported:
        return result
    if ratio == '5:8' and task.get('safe_center_crop') is True:
        result.update(size='2:3',crop='safe_center', minimum_canvas=[960,1440])
        return result
    raise ValueError(f'当前离线通道表不支持精确 {ratio}。请选支持该比例的宿主。'
                     '5:8 仅在已确认两侧安全区后，可在图位设置 safe_center_crop=true 重新建单。')


def crop_return(im, task):
    width,height = task['specification']['size']
    if abs(im.width/im.height/(width/height)-1) <= .01:
        return im, None
    if (not task.get('safe_center_crop') or ratio_of((width,height))!='5:8'
            or abs(im.width/im.height/(2/3)-1) > .01):
        raise ValueError('回传比例与任务不符，禁止拉伸。')
    w = round(im.height*width/height)
    x = (im.width-w)//2
    box = (x,0,x+w,im.height)
    return im.crop(box), list(box)


def resolved(value):
    return visible_text(value) and not scan_copy(value)['hard'] and not re.search(
        r'\{[\w]+\}|^\s*(?:null|none|undefined)\s*$',value,re.I)


def fill_template(template, values):
    missing = set()
    def substitute(m):
        key = m[1]
        if not resolved(values.get(key)):
            missing.add(key)
            return m[0]
        return values[key]
    def walk(v):
        if isinstance(v,dict):
            return {k:walk(x) for k,x in v.items()}
        if isinstance(v,list):
            return [walk(x) for x in v]
        return re.sub(r'\{(\w+)\}',substitute,v) if isinstance(v,str) else v
    return walk(template), missing
