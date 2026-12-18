"""Choose and render a review composition from SKU-bound photographs."""
import tempfile
import re
import unicodedata
from collections import Counter
from functools import lru_cache
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from intake import ROOT, read, sha, write, validate_category_ids
from vision import rgb
from visual_review import duplicate_review
if str(ROOT.parent) not in sys.path:
    sys.path.insert(0, str(ROOT.parent))
from image_quality import inspect_image, pixel_digest
from claim_checks import visible_text, scan_copy, check_claims, scope_evidence
from delivery_rules import cover_issue, license_issue
from product_data import locale_code
from review_binding import validate_binding

CONFIG = ROOT / "composition"
KINDS = {"whole", "scene", "angle", "detail", "state", "action", "scale", "kit", "package", "process", "dimension", "label"}
POLYGONS = {
    "slopeL": [(0,0),(1,0),(1,.85),(0,1)],
    "slopeR": [(0,0),(1,0),(1,1),(0,.85)],
    "valley": [(0,.18),(.5,0),(1,.18),(1,1),(0,1)],
    "slash": [(.04,.08),(1,0),(.96,.92),(0,1)],
}


@lru_cache(maxsize=1)
def _categories():
    names = read(ROOT/"catalog.json")
    index = read(ROOT.parents[1]/"references/market-research/index.json")["categories"]
    groups = {k: item["group"] for k,item in index.items()}
    groups.update(read(CONFIG/"extra-groups.json"))
    if set(groups) != set(names):
        raise ValueError("品类目录与研究、附加分组不一致。")
    return names, groups


def normalize_category(value):
    """Resolve only explicit codes or exact unambiguous names from the shipped catalog."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("品类待核，请提供非空编号或完整名称。")
    key = value.strip()
    names, _ = _categories()
    if key.upper() in names:
        return key.upper()
    found = [k for k,v in names.items() if v.strip().casefold() == key.casefold()]
    if len(found) != 1:
        raise ValueError("品类待核，编号或完整名称不唯一或不存在：" + key)
    return found[0]


resolve_category = normalize_category


def versions(category=None):
    for card in read(CONFIG / "templates.json"):
        scoped = card.pop("category_text", {})
        if category in scoped:
            card.update(scoped[category])
        yield card
        if "variant" in card:
            yield {**card, **card["variant"], "id": card["id"]+"b"}


def rule_for(brief, group=None):
    category = normalize_category(brief.get("category"))
    # Derive this from the trusted catalog even if a caller retained an old group.
    group = _categories()[1][category]
    brief = {**brief, "category": category}
    platform, market, slot = (brief[k] for k in ("platform","market","slot"))
    sites = read(ROOT.parents[1]/"references/market-research/index.json")["channels"]
    if platform not in sites:
        raise ValueError("未知渠道：" + platform)
    if slot not in {"hero","gallery","detail","content_cover"}:
        raise ValueError("图位须为 hero、gallery、detail 或 content_cover")
    file = CONFIG/"platforms"/(platform+".json")
    if not file.exists():
        return None, [], "此渠道已收录商品研究，本轮尚无该入口的构图放行配置。"
    site = read(file)
    if market not in site["regions"]:
        return None, [], "该国站点尚无核实配置。"
    issue=cover_issue(brief,brief)
    if issue:
        return None, [], issue
    slots = dict(site["slots"])
    for unverified in site.get("unverified_slots",{}).get(market,[]):
        slots.pop(unverified,None)
    for override in site["override"]:
        if group in override["groups"] and brief["category"] in override["categories"]:
            slots.update(override["slots"])
    evidence = list(site.get("sources_per_region",{}).get(market,site["sources"]))
    evidence += site.get("sources_per_slot",{}).get(slot,[])
    rule = slots.get(slot)
    entry = brief.get("content_entry")
    orientation = brief.get("cover_format")
    if entry and (not rule or slot != "content_cover" or rule.get("entry") != entry):
        return None, [], "指定的内容发布入口未核实。"
    if orientation:
        formats = rule.get("formats", {}) if rule and slot == "content_cover" else {}
        if orientation not in formats:
            return None, [], "指定的封面方向未核实。"
        rule = {**rule, **formats[orientation]}
    if rule and "category_proof" in rule:
        rule = dict(rule)
        scoped = rule.pop("category_proof")
        if category in scoped:
            rule["proof"] = {**rule["proof"], **scoped[category]}
    return rule, rule.get("sources", evidence) if rule else evidence, site["note"]


def _scope_reason(asset, brief):
    denied=license_issue(asset)
    if denied:
        return f"{denied} 明确限制使用，请核对授权或更换素材"
    for key,scope in (("market","market"),("channel","platform"),("platform","platform")):
        if asset.get(key) not in (None,"",brief.get(scope)):
            return f"{key} 不适用于目标站点"
    if asset.get("locale") not in (None,""):
        target=read(CONFIG/"locales.json").get(brief.get("market"),[None])[0]
        if not visible_text(asset["locale"]) or locale_code(asset["locale"])!=target:
            return "locale 不适用于目标语言"
    return None


def input_assets(brief, folder, batch=None, *, context=None):
    category = normalize_category(brief.get("category")) if batch else None
    records = []
    approved = {}
    if context is None:
        context={}
    if type(brief.get("demo_only",False)) is not bool:
        raise ValueError("demo_only 必须为布尔值。")
    context["demo_only"]=brief.get("demo_only",False)
    if batch:
        manifest = read(batch/"batch.json")
        item = manifest["skus"][brief["sku"]]
        review = read(batch/"review.json")[brief["sku"]]
        if (not isinstance(review,dict) or review.get("group_confirmed") is not True
                or normalize_category(review.get("category")) != category):
            raise ValueError("批次归组或品类尚未确认或与分镜不符。")
        validate_binding(manifest,brief["sku"],review)
        validate_category_ids(manifest["allowed_categories"])
        if category not in manifest["allowed_categories"]:
            raise ValueError("分镜品类超出批次允许范围，请先重新核对批次。")
        if type(review.get("demo_only",False)) is not bool:
            raise ValueError("复核表 demo_only 必须为布尔值。")
        context["demo_only"] |= any(record.get("demo_only") is True for record in (manifest,item,review))
        context["batch_id"]=manifest["batch_id"]
        if brief["platform"] not in manifest["platforms"]:
            context["batch_notice"]="该站点未在批次的生产清单内，仅供跨站构图审阅。"
        else:
            from production import profile
            production_market=profile(brief["platform"])[0]["market"]
            context["batch_production_market"]=production_market
            if brief["market"]!=production_market:
                context["batch_notice"]=(f"批次生产配置为 {brief['platform']} {production_market}，"
                                         f"当前 {brief['market']} 仅供跨站构图审阅。")
        approved = {p["id"]:p for p in item["photos"]}
    for entry in brief.get("assets", []):
        if entry.get("sku")!=brief["sku"] or entry["tag"] not in KINDS:
            raise ValueError("图位素材的 SKU 或类型不一致。")
        mismatch=_scope_reason(entry,brief)
        if mismatch:
            context.setdefault("scope_rejections",[]).append(dict(id=_asset_id(entry),reason=mismatch))
            continue
        if batch:
            photo = approved[entry["photo"]]
            path = batch/photo["path"]
            if sha(path)!=photo["sha256"]:
                raise ValueError("批次原照校验失败。")
            if photo.get("original_path",photo["path"])!=photo["path"] and sha(batch/photo["original_path"])!=photo["original_sha256"]:
                raise ValueError("转换前批次原照校验失败。")
        else:
            path = (folder / entry["file"]).resolve()
        raw_crop = entry.get("crop",[0,0,1,1])
        if (not isinstance(raw_crop, list) or len(raw_crop)!=4 or
                any(type(n) not in (int,float) for n in raw_crop) or
                not (0<=raw_crop[0]<raw_crop[2]<=1 and 0<=raw_crop[1]<raw_crop[3]<=1)):
            raise ValueError("裁切坐标越界。")
        digest = sha(path)
        if entry.get("sha256") and entry["sha256"] != digest:
            raise ValueError("素材摘要与本地文件不一致。")
        info = inspect_image(path)
        box = [round(n*v) for n,v in zip(info["source_size"]*2,raw_crop)]
        if box[0] >= box[2] or box[1] >= box[3]:
            raise ValueError("裁切区域不足一个像素。")
        records.append({**entry, "path":path, "sha256":digest,"crop":raw_crop,
                        "pixel_sha256":info["pixel_sha256"], "pixel_box":box,
                        "effective_pixels":(box[2]-box[0])*(box[3]-box[1])})
    return records


def _asset_id(asset):
    return str(asset.get("asset_id") or asset.get("photo") or asset.get("file") or asset.get("sha256"))


def _measurement_issue(asset,brief):
    """Bind a dimension photograph to its source, independently of overlay claims."""
    record=brief.get("facts",{}).get("measured")
    structured=isinstance(record,dict)
    if structured:
        if (not visible_text(record.get("sku")) or record["sku"]!=brief.get("sku")
                or not visible_text(record.get("market")) or record["market"]!=brief.get("market")
                or record.get("status")!="confirmed"):
            return "量测记录需要当前 SKU、市场和 confirmed 状态"
        issue=_scope_reason(record,brief)
        if issue:
            return "量测记录 "+issue
        if not visible_text(record.get("asset_id")) or record["asset_id"]!=_asset_id(asset):
            return "量测记录与尺寸图编号不符"
        source=record.get("source")
    else:
        source=record
    if not visible_text(source) or scan_copy(source)["hard"]:
        return "缺少可核实的量测记录来源 facts.measured"
    text=unicodedata.normalize("NFKC",source)
    text="".join(c for c in text if unicodedata.category(c)!="Cf")
    if re.search(r"非本款|其他款|其它款|他款|竞品|示意|估算|推测|无依据|不可|不能|禁止|"
                 r"未知|不详|已撤销|已作废|仅供参考|暂无|另款|未验证|未采集|缺失|"
                 r"(?:没有?|缺少?|无|未[经曾]?|尚未|不)(?:本款|有效|任何|进行|完成|做过|对应|可用|实际|尺寸|的|\s)*"
                 r"(?:[实量]测|测量|测过|确认|核实|记录|来源|数据|规格|提供|依据|证据)|"
                 r"\b(?:no(?!\.?\s*\d)|not|without|missing|unverified|unknown|pending|estimated|other sku|wrong sku)\b",
                 text, re.I):
        return "量测来源包含未核实、估算或非本款说明"
    for sku in re.findall(r"(?i)(?<![a-z0-9])(?:sku|款号)(?:\s*[:=#]\s*|\s+)([a-z0-9_-]+)",text):
        if sku!=brief.get("sku"):
            return "量测来源注明了其他 SKU"
    if not structured and not re.search(
            r"实测|量测|测量|尺寸[表图单]|规格[表书图单]|检测报告|"
            r"\b(?:sheet|spec(?:ifications?)?|record|measurements?|report|datasheet)\b",text,re.I):
        return "旧版来源不明确，请用结构化 facts.measured 指定本款量测记录"
    return None


def _eligible(asset, required, brief):
    if "sku" in asset and asset["sku"] != brief.get("sku"):
        return "商品款号不同"
    mismatch=_scope_reason(asset,brief)
    if mismatch:
        return mismatch
    verified = asset.get("verified", [])
    if (not isinstance(verified,list) or not all(isinstance(v,str) for v in verified)
            or not set(required) <= set(verified)):
        return "核验项目不足"
    if asset["tag"] == "dimension":
        markets = asset.get("unit_checked_for")
        if (not isinstance(markets, list) or not markets
                or not all(isinstance(v, str) and v in read(CONFIG/"locales.json") for v in markets)):
            return "unit_checked_for 必须是支持的市场代码数组"
        if brief.get("market") not in markets:
            return "尺寸图单位与标注尚未针对目标市场核对"
        return _measurement_issue(asset,brief)
    return None


def _view_key(asset):
    # Use exactly the same oriented integer coordinates as render().
    key = asset.get("pixel_sha256", asset["sha256"])
    return key, tuple(asset.get("pixel_box", asset["crop"])) if asset["tag"] == "detail" else ()


def _source_crop(asset):
    with Image.open(asset["path"]) as src:
        photo=rgb(src)
    crop=tuple(round(v*photo.size[i%2]) for i,v in enumerate(asset["crop"]))
    if crop[2]<=crop[0] or crop[3]<=crop[1]:
        raise ValueError("裁切区域不足一个像素。")
    return photo.crop(crop)


def _fill(tile,size):
    return ImageOps.fit(tile,size,method=Image.Resampling.LANCZOS)


def _centered_view(asset,size):
    """Match the source rectangle exposed by ImageOps.fit, before interpolation."""
    key,box=_view_key(asset)
    if not asset.get("pixel_box"):
        return key,box
    left,top,right,bottom=box
    w,h=size
    width,height=right-left,bottom-top
    # Integer multiples of the half-pixel coordinates avoid rounding the edges.
    return (key,left+right,top+bottom,min(width*h,height*w))


def bind(card, assets, facts, required, brief=None, *, canvas=None):
    brief = {**(brief or {}),"facts":facts}
    reasons = []
    options = []
    for panel in card["panels"]:
        tag = panel["tag"]
        candidates = [a for a in assets if a["tag"] == tag and not _eligible(a, required, brief)]
        if tag == "dimension":
            candidates.sort(key=lambda a:(-len(set(a.get("verified",[]))),-a.get("effective_pixels",0),
                                        _asset_id(a),a["sha256"],tuple(a["crop"])))
            requested = brief.get("dimension_asset_id")
            if requested is None and isinstance(facts.get("measured"),dict):
                requested=facts["measured"].get("asset_id")
            if requested is not None:
                candidates = [a for a in candidates if _asset_id(a)==requested]
                if len(candidates)!=1:
                    candidates = []
                    reasons.append("指定尺寸图不合格或编号不唯一，请检查 dimension_candidates。")
            if not candidates:
                reasons.extend(sorted({e for a in assets if a["tag"]==tag
                                       if (e := _eligible(a,required,brief))}))
        options.append(candidates)
    # Augment a panel assignment instead of consuming the only eligible image of a later panel.
    # Live previews require two independent photographs, even if one is tagged as detail.
    live=(brief.get("platform")=="tmall" and brief.get("slot")=="content_cover"
          and card.get("id") in ("T17","T18"))
    # Hash the *visible* crop before adding labels, at the same size as render.
    # Keep alternatives in the assignment, so a fourth detail can replace a repeat.
    details=[p for p in card["panels"] if p["tag"]=="detail"]
    fitted={}
    detail_keys={}
    if len(details)>1 and canvas and all(options):
        box=details[0]["box"]
        target=tuple(round(v*canvas[i]/100) for i,v in enumerate(box[2:]))
        candidates=next(group for group in options if group[0]["tag"]=="detail")
        for asset in candidates:
            region=_centered_view(asset,target)
            if region not in fitted and "path" in asset:
                fitted[region]=pixel_digest(_fill(_source_crop(asset),target))
            detail_keys[_view_key(asset)]=fitted.get(region,region)
    def identity(asset):
        if live:
            return asset.get("pixel_sha256",asset["sha256"])
        key=_view_key(asset)
        return detail_keys.get(key,key)
    occupied, assigned = {}, {}
    def place(index, visited):
        for asset in sorted(options[index],key=lambda a:identity(a) in occupied):
            key = identity(asset)
            if key in visited:
                continue
            visited.add(key)
            if key not in occupied or place(occupied[key], visited):
                occupied[key] = index
                assigned[index] = asset
                return True
        return False
    missing = Counter(panel["tag"] for i,panel in enumerate(card["panels"]) if not place(i,set()))
    if live and missing and all(options):
        reasons.append("直播预告整体或场景与局部须用独立原照。")
    if missing["detail"] and len(set(detail_keys.values()))<len(detail_keys):
        reasons.append("画幅适配后的局部画面重复，请改用其他裁切区域或补拍。")
    reasons.extend(f"{tag} 缺 {count} 幅（需符合 {', '.join(required)}）" for tag,count in missing.items())
    reasons += ["缺事实依据 "+key for key in card["facts"] if not facts.get(key)]
    return [assigned[i] for i in sorted(assigned)],reasons


def select(brief, assets):
    brief = {**brief, "category":normalize_category(brief.get("category"))}
    if "dimension_asset_id" in brief:
        if (not isinstance(brief["dimension_asset_id"],str) or not brief["dimension_asset_id"].strip()
                or brief.get("prefer","T14")!="T14"):
            raise ValueError("指定尺寸图需有效素材编号与 T14 图型。")
        brief["prefer"]="T14"
    index = read(ROOT.parents[1]/"references/market-research/index.json")
    meta = index["categories"].get(brief["category"],{})
    groups = read(CONFIG/"extra-groups.json")
    group = meta.get("group",groups.get(brief["category"],""))
    rule,sources,note = rule_for(brief,group)
    rows = list(versions(brief["category"]))
    requested = brief.get("prefer")
    if requested and requested not in {c["id"] for c in rows}:
        raise ValueError("未知模板：" + requested)
    facts=brief.get("facts",{})
    if not isinstance(facts,dict) or any(not visible_text(v) or scan_copy(v)["hard"]
            for k,v in facts.items() if not (k=="measured" and isinstance(v,dict))):
        raise ValueError("facts 需要填写可核对的文字依据。")
    goal=brief.get("goal","识别")
    locale=read(CONFIG/"locales.json").get(brief["market"],["待核","待核"])
    result=dict(sku=brief["sku"],category=brief["category"],group=group,platform=brief["platform"],
                market=brief["market"],slot=brief["slot"],locale=locale,goal=goal,buyer_question=meta.get("question",""),
                sources=sources,policy_note=note,requested=requested,candidates=[])
    study = read(ROOT.parents[1]/"references/market-research/platforms"/(brief["platform"]+".json"))
    pair = next((p for p in study["combinations"] if p["rid"]==brief["category"]), {})
    result["prior_research"] = {key:pair.get(key) for key in ("level","same","other","hero","check")}
    if rule and "proof" in rule:
        result["evidence"] = rule["proof"]
        result["review_canvas"] = rule["size"]
        if rule.get("entry"):
            result["content_entry"] = rule["entry"]
        if brief.get("cover_format"):
            result["cover_format"] = brief["cover_format"]
        if rule.get("file_check"):
            result["file_check"] = rule["file_check"]
        registry=read(CONFIG/"sources.json")
        result["source_links"]=[registry[key] for key in sources]
    if not rule or rule.get("mode")=="hold":
        reason = rule["proof"]["gap"] if rule else "当前市场与图位缺少可用配置。"+note
        return {**result,"status":"review_rules","reason":reason},None,[]
    result["dimension_candidates"] = [
        dict(id=_asset_id(a), reason=_eligible(a, rule["facts"], brief))
        for a in assets if a["tag"]=="dimension"]
    matches=[]
    cfg=read(CONFIG/"canvas.json")
    canvas=rule.get("size",cfg.get(brief["platform"],cfg["default"]))
    for card in rows:
        if "dimension_asset_id" in brief and card["id"]!="T14":
            continue
        if card["id"].removesuffix("b") not in rule["allowed"]:
            result["candidates"].append({"id":card["id"],"status":"slot_excluded"})
            continue
        chosen,reasons=bind(card,assets,facts,rule["facts"],brief,canvas=canvas)
        if reasons:
            result["candidates"].append({"id":card["id"],"status":"missing","why":reasons})
            continue
        relevant = goal in card["goals"]
        score=(card["id"]==requested,relevant,group in card["groups"] if relevant else False,
               card["id"]==("T07" if brief["slot"]=="hero" else "T09"), card["id"]=="T07")
        matches.append((score,card,chosen))
        result["candidates"].append({"id":card["id"],"status":"available"})
    if not matches:
        return {**result,"status":"needs_assets","reason":"本图位可用模板均缺素材或事实依据。"},None,[]
    _,card,chosen=max(matches,key=lambda x:x[0])
    result.update(status="review_draft",selected=card["id"],name=card["name"],logic=card["logic"],
                  check=card["check"],captions=rule["captions"] and len(chosen)>1,
                  reason="按站点、购买问题、品类与已有证据选择。")
    if card["id"]=="T17" and not rule.get("headline"):
        result["logic"]="使用本款场景和实际局部，遵循当前图位的禁字要求。"
    if card["id"]=="T14":
        source=facts["measured"]
        if isinstance(source,dict):
            result["measurement"]={k:source[k] for k in ("sku","market","asset_id","source","status","channel","locale") if k in source}
        else:
            result["measurement"]=dict(source=source,status="legacy_requires_review",asset_id=_asset_id(chosen[0]))
            result["quality_warnings"]=["旧版量测来源尚未绑定 SKU 和市场，请核对原件并补充结构化记录。"]
    if requested and requested!=card["id"]:
        result["reason"]="指定图型在该图位受限或证据不足，已输出备选设计。"
    result["panels"]=[dict(tag=a["tag"],source=a.get("photo",a.get("file")),sha256=a["sha256"],
                           crop=a["crop"],pixel_box=a.get("pixel_box"),pixel_sha256=a.get("pixel_sha256"),caption=a.get("captions",{}).get(locale[0],"") if result["captions"] else "") for a in chosen]
    if brief["slot"]=="content_cover" and rule.get("headline"):
        titles=brief.get("headlines",{})
        if not isinstance(titles,dict) or not isinstance(titles.get(locale[0],""),str):
            raise ValueError("headlines 需要按语言填写文字。")
        result["headline"]=titles.get(locale[0],"")
    ledger=scope_evidence(brief.get("evidence",{}),brief["platform"],locale[0],brief["market"])
    for idx,label in enumerate([result.get("headline",""),*[p["caption"] for p in result["panels"]]]):
        if not isinstance(label,str) or (label and (not visible_text(label) or scan_copy(label)["hard"])):
            raise ValueError("图注或标题为空白、格式异常或含占位内容。")
        if label:
            field="headline" if idx==0 else f"panels[{idx-1}].caption"
            claims=check_claims(label,ledger,brief["sku"],field=field,locale=locale[0])
            if claims:
                result.setdefault("verified_claims",{})[field]=claims
                for claim in claims:
                    for key in claim["evidence_ids"]:
                        result.setdefault("claim_sources",{})[key]=ledger[key]
    if "headline" in result:
        result["headline"]=result["headline"].strip()
    return result,card,chosen


def shape_mask(size, shape):
    w,h=size
    mask=Image.new("L",size,0)
    pen=ImageDraw.Draw(mask)
    if shape in POLYGONS:
        pen.polygon([(round(x*(w-1)),round(y*(h-1))) for x,y in POLYGONS[shape]],fill=255)
    elif shape=="round":
        pen.rounded_rectangle((0,0,w-1,h-1),radius=max(2,int(min(w,h)*.045)),fill=255)
    elif shape=="arc":
        pen.rectangle((0,0,w,int(h*.82)),fill=255)
        pen.ellipse((-w//2,int(h*.56),w*1.5,h-1),fill=255)
    else:
        pen.rectangle((0,0,w,h),fill=255)
    return mask


def caption_font(size):
    for font in ("C:/Windows/Fonts/msyh.ttc","NotoSansCJK-Regular.ttc","DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(font,size)
        except OSError:
            continue
    raise ValueError("找不到用于绘制图注的字体。")


def fit_whole(tile,size,extend):
    fitted=ImageOps.contain(tile,size,method=Image.Resampling.LANCZOS)
    w,h=size
    x,y=(w-fitted.width)//2,(h-fitted.height)//2
    canvas=Image.new("RGB",size,"white")
    if extend:
        # Extend only explicitly verified empty studio margins, never the subject.
        fw,fh=fitted.size
        if fw<w:
            if x:
                canvas.paste(fitted.crop((0,0,1,fh)).resize((x,fh)),(0,y))
            canvas.paste(fitted.crop((fw-1,0,fw,fh)).resize((w-fw-x,fh)),(x+fw,y))
        elif fh<h:
            if y:
                canvas.paste(fitted.crop((0,0,fw,1)).resize((fw,y)),(x,0))
            canvas.paste(fitted.crop((0,fh-1,fw,fh)).resize((fw,h-fh-y)),(x,y+fh))
    canvas.paste(fitted,(x,y))
    return canvas


def _caption_rect(index,geometry,label_box,pad):
    """Find a rectangle still visible after all subsequent masked panels."""
    x,y,w,h,mask=geometry[index]
    visible=mask.copy()
    for px,py,pw,ph,later in geometry[index+1:]:
        dx,dy=px-x,py-y
        if dx<w and dy<h and dx+pw>0 and dy+ph>0:
            visible.paste(0,(dx,dy,dx+pw,dy+ph),later)
    width=label_box[2]-label_box[0]+2*pad
    height=label_box[3]-label_box[1]+2*pad
    if width>w-2*pad or height>h-2*pad:
        raise ValueError("图注超过可读宽度或高度，请缩短。")
    for top in range(h-pad-height,pad-1,-max(1,pad//2)):
        for left in (pad,(w-width)//2,w-width-pad):
            box=(left,top,left+width,top+height)
            if visible.crop(box).getextrema()[0]==255:
                return box
    raise ValueError(f"第 {index+1} 格的图注会被裁切或遮挡，请缩短文案或更换图型。")


def render(card,assets,result,size):
    canvas=Image.new("RGB",size,"white")
    header=0
    if result.get("headline"):
        line=result["headline"]
        font=caption_font(round(size[0]*.052))
        inset=round(size[0]*.055)
        header=round(size[1]*.14)
        draw=ImageDraw.Draw(canvas)
        if "\n" in line or draw.textlength(line,font=font)>size[0]-inset*2:
            raise ValueError("封面标题超出宽度，请缩短后重排。")
        draw.rectangle((0,0,size[0],header),fill="#edeae1")
        draw.text((inset,header//2),line,font=font,anchor="lm",fill="#26362f")
    field=(size[0],size[1]-header)
    geometry=[]
    for panel in card["panels"]:
        x,y,w,h=[round(v*field[i%2]/100) for i,v in enumerate(panel["box"])]
        geometry.append((x,y+header,w,h,shape_mask((w,h),panel["shape"])))
    shown_details=set()
    for index,(asset,record) in enumerate(zip(assets,result["panels"])):
        x,y,w,h,mask=geometry[index]
        tile=_source_crop(asset)
        record["effective_size"] = list(tile.size)
        # Keep all contours for identification, labels, scale references and quantified evidence.
        keep=asset["tag"] in {"whole","angle","kit","label","package","dimension","scale","state"}
        factor = (min if keep else max)(w / tile.width, h / tile.height)
        if factor > 1:
            record["upscale"] = round(factor, 4)
            result.setdefault("quality_warnings",[]).append(
                f"{asset['tag']} 有效区域 {tile.width}×{tile.height}，需放大 {factor:.2f} 倍，仅供构图审阅。")
        if keep:
            tile=fit_whole(tile,(w,h),"empty_edges" in asset.get("verified",[]))
        else:
            tile=_fill(tile,(w,h))
        if asset["tag"]=="detail":
            digest=pixel_digest(tile)
            if digest in shown_details:
                raise ValueError("画幅适配后出现重复局部，请调整裁切后重排。")
            shown_details.add(digest)
            record["fitted_pixel_sha256"]=digest
        label=record["caption"]
        if label:
            draw=ImageDraw.Draw(tile)
            font=caption_font(max(15,round(size[0]*.04)))
            pad=max(5,round(size[0]*.008))
            if "\n" in label or "\r" in label or draw.textlength(label,font=font)>w-4*pad:
                raise ValueError("图注超过可读宽度，请缩短："+label)
            box=draw.textbbox((0,0),label,font=font,anchor="lt")
            left,top,right,bottom=_caption_rect(index,geometry,box,pad)
            record["caption_box"]=[x+left,y+top,x+right,y+bottom]
            draw.rounded_rectangle((left,top,right-1,bottom-1),radius=pad,fill="#172825")
            draw.text((left+pad-box[0],top+pad-box[1]),label,fill="white",font=font,anchor="lt")
        canvas.paste(tile,(x,y),mask)
    return canvas


def build(brief_path,out,batch=None):
    brief=read(brief_path)
    if out.exists():
        raise ValueError("请选择新的输出目录，原审阅稿将保留。")
    context={}
    assets=input_assets(brief,brief_path.parent,batch,context=context)
    result,card,chosen=select(brief,assets)
    result.update(context)
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        staging=Path(temp)/"draft";staging.mkdir()
        if card:
            cfg=read(CONFIG/"canvas.json")
            size=tuple(result.get("review_canvas",cfg.get(brief["platform"],cfg["default"])))
            image=render(card,chosen,result,size)
            if len(chosen)>1:
                # Compare only panels that claim separate exposures, never the legitimate detail crops.
                items = [(str(i+1)+"-"+a["tag"],a["path"]) for i,a in enumerate(chosen) if a["tag"]!="detail"]
                if len(items)>1:
                    result["similar_pairs"] = duplicate_review(items,staging/"similarity.html")
            image.save(staging/"preview.jpg",quality=94,subsampling=0)
            check = result.get("file_check")
            if check:
                preview = staging/"preview.jpg"
                with Image.open(preview) as exported:
                    w, h = exported.size
                    a, b = check["aspect"]
                    if (exported.format != check["format"] or w*b != h*a
                            or min(w,h) < check["min_side"] or preview.stat().st_size > check["max_bytes"]):
                        raise ValueError("实际导出文件未达到该图位的格式、尺寸或大小要求。")
                result["checked_bytes"] = preview.stat().st_size
            image.thumbnail((200,200),Image.Resampling.LANCZOS)
            image.save(staging/"thumbnail.jpg",quality=92)
            result.update(size=size,preview_sha256=sha(staging/"preview.jpg"))
        write(staging/"decision.json",result)
        staging.rename(out)
    return result


def command(args):
    result=build(args.brief.resolve(),args.out.resolve(),args.batch.resolve() if args.batch else None)
    print(result["sku"],result["status"],result.get("name",""),args.out/"decision.json")
