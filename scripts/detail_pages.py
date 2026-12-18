"""Render a continuous product detail page from a reviewed single-SKU gallery."""
import hashlib
import json
import re
import sys
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from types import SimpleNamespace

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageOps
from claim_checks import check_claims, scan_copy, visible_text, scope_evidence
from localized_copy import validate_copy
from commercial_checks import check_offer, norm
from delivery_rules import reviewer_ok
from functools import lru_cache

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FONT = ROOT / "assets/fonts/NotoSansSC-Regular.otf"
TITLES = {"zh": ("商品全貌", "细节近看"), "en": ("Product overview", "A closer look"),
          "de": ("Produkt im Überblick", "Details"),
          "ru": ("Общий вид", "Детали крупным планом")}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def from_delivery(run, target_id):
    from delivery import verify_package, snapshot, verify_current
    folder=run/'delivery'
    if not (run/'plan.json').is_file() or not (run/'delivery-check.json').is_file():
        raise ValueError('缺少任务计划或当前交付状态。请从完整任务目录复验，独立归档仅供查阅。')
    record=snapshot(run)
    manifest=verify_package(folder,record)
    check=read(run/'delivery-check.json')
    if (not isinstance(check,dict) or check.get('status')!='reviewed_delivery'
            or check.get('zip_sha256')!=digest(folder/'delivery.zip')
            or check.get('manifest_sha256')!=digest(folder/'manifest.json')):
        raise ValueError('当前完整交付状态未通过或清单已变化。')
    inputs=check.get('inputs')
    if not isinstance(inputs,dict) or not all(isinstance(inputs.get(k),str) and inputs[k].strip() for k in ('copy','review')):
        raise ValueError('缺少当前审核路径，请重新运行 finish。')
    verify_current(run,record,run/inputs['copy'],run/inputs['review'])
    copies=read(folder/'copy.json')
    if target_id is None and len(copies)==1:
        target_id=next(iter(copies))
    if target_id not in copies:
        raise ValueError('请用 --target 指定唯一目标，例如 target-01。')
    tasks=[t for t in read(folder/'specifications.json') if t['target']==target_id]
    if not tasks or len({(t['platform'],t['market'],t['locale']) for t in tasks})!=1:
        raise ValueError('目标的市场或语言不唯一。')
    first=tasks[0]
    rows={i['task']:i for i in manifest['images']}
    assets={t['id']:folder/rows[t['id']]['file'] for t in tasks}
    product=read(folder/'product-data.json')
    facts={'name':copies[target_id]['title']}
    claims={}
    applicable=scope_evidence(product['target_claim_evidence'][target_id],first['platform'],first['locale'],first['market'])
    for key,item in applicable.items():
        if item.get('status') in ('confirmed','supported') and item.get('sku')==product['sku']:
            facts['claim.'+key]=item['value']
            claims['claim.'+key]={k:v for k,v in item.items() if k!='id'}
    for i,s in enumerate(product.get('locked_features') or []):
        facts['visible.'+str(i)]=s
    notices=[]
    for t in tasks:
        notices.extend(rows[t['id']].get('quality',{}).get('warnings',[]))
        gap=t['specification'].get('proof',{}).get('gap')
        if gap:
            notices.append(gap)
    if manifest.get('demo_only'):
        notices.append('演示素材，不能用于正式发布。')
    report=dict(status='WARNING' if notices else 'PASS',notices=sorted(set(notices)),
                demo_only=manifest.get('demo_only',False))
    job=dict(sku=manifest['sku'],category=product.get('category'),platform=first['platform'],market=first['market'],
             target_id=target_id,locale=first['locale'],labelled=[t['id'] for t in tasks if t['image_text']])
    return job,report,assets,facts,claims


def sources(run):
    if (run/'delivery/manifest.json').exists():
        return digest(run/'delivery/manifest.json'),digest(run/'delivery/product-data.json')
    return digest(run/'qa-report.json'),digest(run/'product.json')


def gallery(run, target_id=None):
    if (run/'delivery/manifest.json').exists():
        return from_delivery(run,target_id)
    if target_id is not None:
        raise ValueError('单品图库不接受其他目标编号。')
    job = read(run / "job.json")
    if job.get('schema')=='gallery/v2':
        from studio import verify_gallery
        verify_gallery(run,require_current=True)
    card = read(run / "product.json")
    report = read(run / "qa-report.json")
    if card["sku"] != job["sku"] or report["status"] not in {"PASS", "WARNING"} or report["failures"]:
        raise ValueError("请先用同 SKU 已通过文件及视觉复核的图库。")
    if job.get('schema')!='gallery/v2':
        report=dict(report,status='WARNING',demo_only=True,
                    notices=[*report.get('notices',[]),'旧版图库缺少新版绑定，仅限回顾。'])
    archives = list((run / "delivery").glob("*.zip"))
    if len(archives) != 1:
        raise ValueError("请保留本次图库唯一的原始交付 ZIP。")
    try:
        with zipfile.ZipFile(archives[0]) as frozen:
            for record in ("job.json", "product.json", "qa-report.json"):
                if frozen.read(record) != (run / record).read_bytes():
                    raise ValueError("任务、商品证据或质检记录与已交付图库不符。")
    except zipfile.BadZipFile as err:
        raise ValueError("源图库 ZIP 无法读取。") from err
    assets = {}
    for item in report["files"]:
        name = item["file"]
        if Path(name).name != name or item["role"] not in job["roles"]:
            raise ValueError("质检记录与图位不一致。")
        path = run / "delivery" / name
        if not path.is_file() or digest(path) != item["sha256"]:
            raise ValueError("图库交付文件缺失或内容已改变。")
        assets[item["role"]] = path
    if set(assets) != set(job["roles"]):
        raise ValueError("质检记录未覆盖所选图位。")
    facts = {"name": card["name"]}
    facts.update({f"visible.{i}": v for i, v in enumerate(card["locked_features"])})
    dimensions = {}
    if job.get("brief_sha256"):
        path = run / "brief.json"
        if digest(path) != job["brief_sha256"]:
            raise ValueError("分镜与冻结版本不符。")
        for key, item in read(path)["evidence"].items():
            if item["status"] in {"visible", "confirmed", "supported"}:
                facts["brief." + key] = item["fact"]
                if item["status"] != "visible":
                    dimensions["brief." + key] = {k:v for k,v in item.items() if k!='id'}
    # Verify the recorded overlay language even for single-SKU and legacy galleries.
    locale_table=read(ROOT/'scripts/visual_batch/composition/locales.json')
    locale=locale_table.get(job['market'],[''])[0]
    overlays={}
    if job.get('brief_sha256'):
        overlays={k:v.get('final_copy',[]) for k,v in read(run/'brief.json').get('frames',{}).items()}
    for role in assets:
        task=run/'tasks'/(role+'.json')
        if task.is_file() and job.get('schema')=='gallery/v2':
            overlays[role]=read(task).get('final_copy') or overlays.get(role,[])
    job=dict(job,locale=locale,labelled=[k for k,v in overlays.items() if v])
    return job, report, assets, facts, dimensions


def page_locale(job, language):
    if language not in TITLES:
        raise ValueError('详情页支持 zh、en、ru、de。')
    original=job.get('locale','')
    if original.split('-')[0]==language:
        return original
    return {'zh':'zh-CN','en':'en-US','de':'de-DE','ru':'ru-RU'}[language]


def check_page_text(title,body,locale):
    content={'title':title}
    if body:
        content['description']=body
    issues=validate_copy(content,locale)
    if any(i['severity']=='error' for i in issues):
        raise ValueError('详情页文字与所选语言不匹配或含未处理内容。')
    full=title+' '+body
    if locale.startswith('zh') and re.search('[A-Za-z]{3,}',full) and not re.search(r'[㐀-鿿]',full):
        raise ValueError('中文模块缺少中文内容，请核对语言。')
    if locale.startswith(('en','de')) and not re.search(r'[A-Za-zÀ-ɏ]',full) and re.search(r'[㐀-鿿Ѐ-ԯ]',full):
        raise ValueError('详情页文字与所选语言不匹配。')
    return [i['message'] for i in issues if i['code'] in ('wrong_script','compound_layout','regional_spelling')]


def draft(args):
    job, _, assets, facts, _ = gallery(args.run,getattr(args,'target',None))
    page_locale(job,args.locale)
    first, detail = TITLES[args.locale]
    modules = [dict(role=role, layout="cover" if i == 0 else "feature",
                    title=first if i == 0 else detail, body="", evidence=["name"])
               for i, role in enumerate(assets)]
    plan = dict(sku=job["sku"], platform=job["platform"], market=job["market"],
                locale=args.locale, width=750, paper="#F3F0E9", ink="#252D29",
                reviewed_by="", modules=modules, available_evidence=facts)
    plan['target_id']=job.get('target_id')
    plan['source_binding']=list(sources(args.run))
    if args.style:
        style = read(args.style)
        for key in ("width", "paper", "ink"):
            plan[key] = style[key]
        plan["style_id"] = style["style_id"]
    args.dest.parent.mkdir(parents=True, exist_ok=True)
    with args.dest.open("x", encoding="utf-8") as stream:
        json.dump(plan, stream, ensure_ascii=False, indent=2)
    print(args.dest)


def font_coverage(path):
    from fontTools.ttLib import TTFont
    with TTFont(path, fontNumber=0) as font:
        return set(font.getBestCmap())


def wrap(value, font, limit):
    lines = []
    for paragraph in value.split("\n"):
        # Group Latin/Cyrillic words; CJK text admits breaks between characters.
        tokens = re.findall(r"[A-Za-z\u00C0-\u024F\u0400-\u052F0-9][A-Za-z\u00C0-\u024F\u0400-\u052F0-9’'‑-]*| +|.", paragraph)
        line = ""
        units = []
        for token in tokens:
            if units and (unicodedata.category(token[0]) in {"Pe", "Pf"} or token in "，。、：；！？…"
                          or unicodedata.category(units[-1][-1]) in {"Ps", "Pi"}):
                units[-1] += token
            else:
                units.append(token)
        for token in units:
            candidate = line + token
            if font.getlength(candidate.rstrip()) > limit:
                if line.strip():
                    lines.append(line.rstrip())
                line = token.lstrip()
            else:
                line = candidate
            if font.getlength(line.rstrip()) > limit:
                raise ValueError("有无法在本栏放下的词或编号。请调整版式或断行。")
        lines.append(line.rstrip())
    return lines


def draw_lines(page, text, font, x, y, width, fill):
    draw = ImageDraw.Draw(page)
    for line in wrap(text, font, width):
        rect = draw.textbbox((x, y), line, font=font, anchor="lt")
        if rect[0] < 0 or rect[2] > min(x + width, page.width) or rect[3] > page.height:
            raise ValueError("文字超出画布。")
        draw.text((x, y), line, font=font, fill=fill, anchor="lt")
        y += round(font.size * 1.42)
    return y


def render_module(src, module, width, colors, fonts):
    margin = round(width * .066)
    layout = module["layout"]
    if layout not in {"cover", "feature", "plate"}:
        raise ValueError("未知的详情模块版式。")
    with Image.open(src) as opened:
        im = opened.convert("RGB")
    if "crop" in module:
        l, t, r, b = module["crop"]
        if not all(type(n) in (int,float) for n in (l,t,r,b)) or not (0 <= l < r <= 1 and 0 <= t < b <= 1):
            raise ValueError("裁切范围需要使用 0 到 1 的有效坐标。")
        box = tuple(round(v * n) for v, n in zip((l,t,r,b), im.size * 2))
        if box[2] <= box[0] or box[3] <= box[1]:
            raise ValueError("裁切区域小于一个像素。")
        im = im.crop(box)
    split = layout == "feature"
    box_w = round(width * .48) if split else width - margin * 2
    box_h = round(width * (.62 if split else .96))
    if min(im.size)<2 or min(box_w/im.width,box_h/im.height)>1:
        raise ValueError(f"详情图有效像素不足 {im.width}×{im.height}，不能放大填充 {box_w}×{box_h}，请放宽裁切或减小页宽。")
    fit=min(box_w/im.width,box_h/im.height)
    if min(fit*im.width/box_w,fit*im.height/box_h)<0.05:
        raise ValueError("图片排版后任一边不足预留区域的 5%，请调整裁切或版式。")
    photo = ImageOps.contain(im, (box_w, box_h), Image.Resampling.LANCZOS)
    text_x = margin + box_w + margin // 2 if split else margin
    text_w = width - text_x - margin
    title, body = module["title"], module["body"]
    title_font, body_font = fonts
    headline_h = len(wrap(title, title_font, text_w)) * round(title_font.size * 1.42)
    copy_h = headline_h
    if body:
        copy_h += margin // 3 + len(wrap(body, body_font, text_w)) * round(body_font.size * 1.42)
    if split:
        height = max(photo.height, copy_h) + 2 * margin
        ty = (height - copy_h) // 2
        py = (height - photo.height) // 2
    else:
        height = 2 * margin + copy_h + margin // 2 + photo.height
        ty = margin if layout == "cover" else margin + photo.height + margin // 2
        py = margin + copy_h + margin // 2 if layout == "cover" else margin
    if height > width * 3:
        raise ValueError("模块文字过长，请拆成两个购买问题。")
    paper, ink = colors
    page = Image.new("RGB", (width, height), paper)
    page.paste(photo, (margin + (box_w - photo.width) // 2, py))
    y = draw_lines(page, title, title_font, text_x, ty, text_w, ink)
    if body:
        draw_lines(page, body, body_font, text_x, y + margin // 3, text_w, ink)
    return page


@lru_cache(maxsize=1)
def product_words():
    vocabulary=read(ROOT/'scripts/visual_batch/label-terms.json')
    vocabulary.update({
        'umbrella':['雨伞','遮阳伞','阳伞','umbrella','umbrellas','regenschirm','зонт','зонтик'],
        'scarf':['围巾','丝巾','scarf','scarves','schal','шарф']})
    vocabulary.setdefault('C07',[]).extend(['regenjacke','дождевик'])
    return {key:re.compile('|'.join(re.escape(norm(term)) if re.search('[一-龥]',term)
                    else r'(?<!\w)'+re.escape(norm(term))+r'(?!\w)' for term in terms if term))
            for key,terms in vocabulary.items() if terms}


def check_identity(title,body,facts,refs,category):
    # Conservative lexical check. Setting a reference ID alone is not semantic evidence.
    def detected(text):
        return {k for k,pat in product_words().items() if pat.search(norm(text))}
    support=detected(' '.join(str(facts[k]) for k in ['name',*refs]))|{category}
    if detected(title)-support:
        raise ValueError('标题中的商品类别与本款及所引证据不符。')
    for line in re.split(r'[，,。.!?；;\n]',body):
        if (re.search(r'gift|included|comes with|free |contains|附送|含有|赠送|赠品|配有|内含|подарок|geschenk',norm(line))
                and detected(line)-support):
            raise ValueError('随附商品未在所引事实中得到确认。')


def render(args):
    initial_plan=digest(args.plan)
    plan = read(args.plan)
    if not isinstance(plan,dict):
        raise ValueError('详情分镜必须是 JSON 对象。')
    job, report, assets, facts, dimensions = gallery(args.run,plan.get("target_id"))
    src_sha,prod_sha=sources(args.run)
    if (job.get('target_id')!=plan.get('target_id') or
            plan.get('source_binding')!=[src_sha,prod_sha]):
        raise ValueError('详情页来源已变更，请重新生成草稿并复核。')
    if any(plan.get(k) != job[k] for k in ("sku", "platform", "market")):
        raise ValueError("页面与图库 SKU、平台或站点不一致。")
    if plan.get("available_evidence",facts)!=facts:
        raise ValueError("商品证据清单与已核来源不一致，请从原交付重新生成草稿。")
    if not reviewer_ok(plan.get("reviewed_by")):
        raise ValueError("请先核对文案与引用的商品依据，并填写 reviewed_by。")
    width = plan["width"]
    modules = plan["modules"]
    if not isinstance(modules,list) or type(width) is not int or not 320 <= width <= 2400 or not 1 <= len(modules) <= 32:
        raise ValueError("支持 320–2400 像素宽、1–32 个模块。")
    if plan["locale"] not in TITLES or args.dest.exists():
        raise ValueError("请选择支持的语言和全新的交付目录。")
    colors = [ImageColor.getrgb(plan[k]) for k in ("paper", "ink")]
    if any(len(c) != 3 for c in colors):
        raise ValueError("请使用不透明背景色和字色。")
    def luminance(rgb):
        values = [v / 255 for v in rgb]
        return sum(w * (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4)
                   for v, w in zip(values, (.2126, .7152, .0722)))
    low, high = sorted(map(luminance, colors))
    if (high + .05) / (low + .05) < 4.5:
        raise ValueError("文字和底色对比度不足 4.5。")
    font_path = args.font or DEFAULT_FONT
    initial_font=digest(font_path)
    coverage = font_coverage(font_path)
    locale=page_locale(job,plan['locale'])
    language_notes=set()
    args.dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.dest.parent) as temp:
        output = Path(temp) / "page"
        output.mkdir()
        y = 0
        slices = []
        for i, module in enumerate(modules, 1):
            title, body = module["title"], module.get("body", "")
            if not isinstance(title, str) or not title.strip() or not isinstance(body, str) or len(title + body) > 1800:
                raise ValueError("每屏须有明确标题，过长文案请先拆分。")
            role = module["role"]
            refs = module["evidence"]
            if role not in assets or not isinstance(refs, list) or not refs or any(k not in facts for k in refs):
                raise ValueError("模块图像或商品证据无法追溯到本次图库。")
            copy = title + "\n" + body
            missing = sorted(set(c for c in copy if c != "\n" and ord(c) not in coverage))
            if missing:
                raise ValueError("所选字体缺字：" + "".join(missing[:12]))
            if (role in job.get('labelled',[]) and plan['locale']!=job['locale'].split('-')[0]):
                raise ValueError('已有图中文字与目标语言不同，请先取得该语言已审底图。')
            if not visible_text(title) or scan_copy(copy)['hard']:
                raise ValueError('详情页含空标题、占位或内部批注。')
            language_notes.update(check_page_text(title,body,locale))
            allowed=scope_evidence({k:dimensions[k] for k in refs if k in dimensions},job['platform'],locale,job['market'])
            if any(k in dimensions and k not in allowed for k in refs):
                raise ValueError('引用证据不适用于当前详情页语言或市场。')
            check_identity(title,body,facts,refs,job.get('category'))
            check_offer(copy,allowed,locale=locale)
            check_claims(copy,allowed,job['sku'],field='详情页',locale=locale)
            scale = .058 if module["layout"] == "cover" else .046
            fonts = [ImageFont.truetype(str(font_path), round(width * s)) for s in (scale, .030)]
            page = render_module(assets[role], dict(module, body=body), width, colors, fonts)
            end = y + page.height
            if width * end > 42_000_000:
                raise ValueError("长图超出本地渲染像素预算，请减小宽度或拆分方案。")
            name = f"section-{i:02}.png"
            page.save(output / name)
            slices.append(dict(file=name, top=y, bottom=end, role=role, source=digest(assets[role]),
                               evidence={k: facts[k] for k in refs}, sha256=digest(output / name)))
            y = end
        long_page = Image.new("RGB", (width, y))
        for row in slices:
            with Image.open(output / row["file"]) as im:
                long_page.paste(im, (0,row["top"]))
        long_page.save(output / "detail.png")
        with Image.open(output / "detail.png") as saved:
            for row in slices:
                with Image.open(output / row["file"]) as im:
                    if ImageChops.difference(saved.crop((0,row["top"],width,row["bottom"])), im).getbbox():
                        raise ValueError("长图与分片像素不一致。")
        dump(output / "plan.json", plan)
        dump(output / "manifest.json", dict(sku=job["sku"], platform=job["platform"], market=job["market"],
             locale=plan["locale"],locale_profile=locale,language_review=sorted(language_notes),
             size=[width,y], reviewer=plan["reviewed_by"], font_sha256=initial_font,
             style_id=plan.get("style_id"), source_qa_sha256=src_sha,product_sha256=prod_sha,
             target_id=job.get('target_id'),demo_only=report.get('demo_only',False),
             source_qa=report["status"], source_notices=report.get("notices", []),
             plan_sha256=digest(output/"plan.json"), page_sha256=digest(output/"detail.png"),
             pixel_reassembly="passed", scope="详情页设计稿；需在目标店铺复核上传要求和最终陈列。", sections=slices))
        with zipfile.ZipFile(output / "details.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
            for file in sorted(output.iterdir()):
                if file.suffix != ".zip":
                    bundle.write(file, file.name)
        # Re-open live signoff and all source digests at the publication boundary.
        fresh,_,fresh_assets,_,_=gallery(args.run,plan.get('target_id'))
        if (fresh!=job or sources(args.run)!=(src_sha,prod_sha) or digest(args.plan)!=initial_plan
                or digest(font_path)!=initial_font or any(digest(fresh_assets[r['role']])!=r['source'] for r in slices)):
            raise ValueError('渲染过程中输入已改变，本次未交付，请重新检查。')
        output.rename(args.dest)
    print(args.dest / "detail.png")


def batch(args):
    try:
        jobs,keys=validate_batch_list(args)
    except (OSError,KeyError,ValueError,TypeError) as exc:
        # An invalid new list must not leave a previous green batch report as current.
        report=args.dest/'batch-report.json'
        if report.is_file():
            from visual_batch.intake import write
            import uuid
            write(report,[dict(state='failed',attempt_id=uuid.uuid4().hex,issue=str(exc))])
        raise
    return run_batch(args,jobs,keys)


def validate_batch_list(args):
    """Render independent page plans; reruns reuse only an identical, intact delivery."""
    jobs = read(args.list)
    if not isinstance(jobs, list) or not jobs:
        raise ValueError("批次清单需要非空数组。")
    if any(not isinstance(entry,dict) or 'id' not in entry for entry in jobs):
        raise ValueError('批次必须提供逐项唯一 ID。')
    keys = [entry["id"] for entry in jobs]
    if any(not isinstance(k, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", k)
           or k.upper() in {"CON", "PRN", "AUX", "NUL", *("COM" + str(i) for i in range(1,10)),
                           *("LPT" + str(i) for i in range(1,10))} for k in keys):
        raise ValueError("批次 id 需要使用可作为目录名的英数、短横线或下划线。")
    if len({k.casefold() for k in keys}) != len(keys):
        raise ValueError("批次 id 须唯一。")
    return jobs,keys


def run_batch(args,jobs,keys):
    args.dest.mkdir(parents=True, exist_ok=True)
    import uuid
    attempt=uuid.uuid4().hex
    results = []
    def checkpoint():
        remaining=[dict(id=k,state='pending',attempt_id=attempt) for k in keys[len(results):]]
        with tempfile.NamedTemporaryFile(mode='w',dir=args.dest,encoding='utf8',delete=False) as tmp:
            json.dump(results+remaining,tmp,ensure_ascii=False,indent=2)
        Path(tmp.name).replace(args.dest/'batch-report.json')
    checkpoint()
    for item in jobs:
        key = item["id"]
        dest = args.dest / key
        try:
            run = args.list.parent / item["run"]
            plan = args.list.parent / item["plan"]
            font = args.list.parent / item["font"] if item.get("font") else DEFAULT_FONT
            if dest.exists():
                gallery(run,read(plan).get("target_id"))
                m = read(dest / "manifest.json")
                if (read(plan) != read(dest / "plan.json") or digest(font) != m["font_sha256"]
                        or sources(run)[0] != m["source_qa_sha256"]
                        or sources(run)[1] != m["product_sha256"]
                        or digest(dest / "plan.json") != m["plan_sha256"]
                        or digest(dest / "detail.png") != m["page_sha256"]
                        or any(digest(dest / r["file"]) != r["sha256"] for r in m["sections"])):
                    raise ValueError("已有交付与当前输入不同或不完整，请使用新的批次 id。")
                names = {"detail.png", "plan.json", "manifest.json", *(r["file"] for r in m["sections"])}
                with zipfile.ZipFile(dest / "details.zip") as archive:
                    if (len(archive.namelist()) != len(names) or set(archive.namelist()) != names
                            or any(archive.read(n) != (dest / n).read_bytes() for n in names)):
                        raise ValueError("交付包与目录不一致。")
                gallery(run,read(plan).get('target_id'))
                state = "reused" 
            else:
                render(SimpleNamespace(run=run, plan=plan, dest=dest, font=font))
                state = "rendered"
            results.append(dict(id=key, state=state))
        except Exception as err:
            results.append(dict(id=key,state='failed',error=str(err),kind=type(err).__name__))
        results[-1]['attempt_id']=attempt
        checkpoint()
    history=args.dest/'_attempts'
    history.mkdir(exist_ok=True)
    dump(history/(attempt+'.json'),results)
    if any(row["state"] == "failed" for row in results):
        raise ValueError("部分详情页未完成，见 batch-report.json。")
    print(args.dest / "batch-report.json")


def arguments(sub):
    p = sub.add_parser("detail-draft", help="从已交付图库建立连续详情页分镜")
    p.add_argument("--run", type=Path, required=True)
    p.add_argument("--dest", type=Path, required=True)
    p.add_argument("--target",help="完整交付的目标编号，多目标时必填")
    p.add_argument("--locale", choices=TITLES, default="zh")
    p.add_argument("--style", type=Path, help="跨页面复用的样式 JSON")
    p.set_defaults(action=draft)
    p = sub.add_parser("detail-render", help="生成连续详情长图、无缝分片和交付包")
    for name in ("run", "plan", "dest"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--font", type=Path, help="已获授权的本地 OTF/TTF 字体")
    p.set_defaults(action=render)
    p = sub.add_parser("detail-batch", help="按清单生成或继续多个已复核图库的详情页")
    p.add_argument("--list", type=Path, required=True)
    p.add_argument("--dest", type=Path, required=True)
    p.set_defaults(action=batch)
