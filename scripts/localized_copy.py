"""Select locale-scoped product copy and prepare a traceable language review.

This module checks structure and observable text defects. Linguistic judgment and
claim-to-evidence matching are recorded by the host after reviewing the product.
"""
import argparse
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import re
from functools import lru_cache
from claim_checks import check_claims, scan_copy, visible_text, scope_evidence, validate_evidence, number_text
from commercial_checks import check_offer


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "references" / "localization" / "locales.json"
FIELDS = ("title", "bullets", "description", "image_text", "attributes", "keywords")
LIST_FIELDS = {"bullets", "image_text", "keywords"}
HAN = re.compile(r"[\u3400-\u9fff]")
CYRILLIC = re.compile(r"[\u0400-\u04ff]")
CLAIMS = re.compile(
    r"\b(?:guaranteed|certified|clinically|waterproof|hypoallergenic|antibacterial|best|No\.?\s*1|"
    r"сертифицирован\w*|гипоаллерген\w*|антибактериальн\w*|водонепроницаем\w*|"
    r"гарантирован\w*|лучший|лучшая|лучшие|wasserdicht|zertifiziert|garantiert)\b|"
    r"医用|治疗|认证|防水|抗菌|低敏|第一|销量冠军|终身保修", re.I
)


def canonical_locale(value):
    parts = str(value).strip().replace("_", "-").split("-")
    return "-".join([parts[0].lower(), *[p.upper() if len(p) == 2 else p.title() for p in parts[1:]]])


@lru_cache(maxsize=1)
def _profiles():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def locale_profile(locale):
    return deepcopy(_profiles().get(canonical_locale(locale)))


def layout_count(text, locale):
    """Internal layout counts, independent from the platform character limits."""
    key = canonical_locale(locale)
    key = {"zh":"zh-CN", "en":"en-US", "ru":"ru-RU", "de":"de-DE"}.get(key,key)
    profile = _profiles().get(key)
    if not profile:
        raise ValueError(f"无此地区的排版计数配置 {locale}")
    mode = profile["layout_count"]
    if mode == "words":
        return {"count": len(text.split()), "unit":"words"}
    if mode not in ("trimmed_characters", "nonspace_characters"):
        raise ValueError("未知的内部计数单位")
    n = len(text.strip()) if mode == "trimmed_characters" else sum(not c.isspace() for c in text)
    return {"count": n, "unit":"characters"}


def exact_locale(mapping, locale):
    entries = [value for key, value in mapping.items() if canonical_locale(key) == locale]
    if len(entries) > 1:
        raise ValueError("同一 locale 存在重复拼写，先消除 en_US/en-US 等重复项")
    return entries[0] if entries else {}


def copy_fields(values):
    result = {field: deepcopy(values[field]) for field in FIELDS if field in values}
    if "title" not in result and "name" in values:
        result["title"] = deepcopy(values["name"])
    return result


def selected_copy(product, locale, channel):
    """Only fields explicitly stored under the requested locale become copy."""
    result, provenance = {}, {}
    scoped = product.get("channels", {}).get(channel, {})
    layers = [
        (f"localized.{locale}", exact_locale(product.get("localized", {}), locale)),
        (f"channels.{channel}.locales.{locale}", exact_locale(scoped.get("locales", {}), locale)),
    ]
    for source, values in layers:
        if not isinstance(values, dict):
            raise ValueError(f"{source} 需要是对象")
        for field, value in copy_fields(values).items():
            result[field] = value
            provenance[field] = {"scope": source, "input_field": "name" if field == "title" and "title" not in values else field}
    return result, provenance


def text_items(copy):
    for field in FIELDS:
        value = copy.get(field)
        if isinstance(value, str):
            yield field, value
        elif isinstance(value, list):
            for index, text in enumerate(value):
                if isinstance(text, str):
                    yield f"{field}[{index}]", text
        elif isinstance(value, dict):
            for key, text in value.items():
                if isinstance(text, (str, int, float)):
                    yield f"{field}.{key}", str(text)


def validate_copy(copy, locale, limits=None):
    """Return machine-observable issues, with source-scoped limits only."""
    issues = []
    locale = canonical_locale(locale)

    def add(code, severity, field, message):
        issues.append(dict(code=code, severity=severity, field=field, message=message))

    if not isinstance(copy,dict):
        raise ValueError("copy 必须是对象")
    for field in FIELDS:
        if field not in copy:
            continue
        value = copy[field]
        valid = isinstance(value, dict) if field == "attributes" else isinstance(value, list) if field in LIST_FIELDS else isinstance(value, str)
        if not valid:
            add("invalid_type", "error", field, "文案字段类型不符，标题和详情用字符串，要点/图中文字/关键词用字符串数组，属性用对象")
        if field in LIST_FIELDS and isinstance(value, list) and any(not visible_text(v) for v in value):
            add("invalid_type", "error", field, "数组中的每项需要是非空字符串")
        if field == "attributes" and isinstance(value, dict) and any(not isinstance(v, (str, int, float)) or isinstance(v, bool) for v in value.values()):
            add("invalid_type", "error", field, "属性值使用可展示的字符串或数值")

    if isinstance(copy.get("attributes"),dict):
        for key,value in copy["attributes"].items():
            if not visible_text(key) or scan_copy(key)["hard"]:
                add("placeholder","error",f"attributes.{key}","属性名不能为空或含有占位符")
            if isinstance(value,float) and not Decimal(str(value)).is_finite():
                add("invalid_type","error",f"attributes.{key}","属性值必须是有限数")
    for field, text in text_items(copy):
        if field.startswith("attributes.") and not visible_text(text):
            add("empty_attribute", "error", field, "属性不能为空")
        scan = scan_copy(text)
        if scan["hard"]:
            add("placeholder", "error", field, "成品文字包含占位符或内部待办")
        if scan["soft"]:
            add("possible_internal_note", "review", field, "核对括注、暂定或内部建议是否属于成品文字")
        if locale == "de-DE" and any(len(token)>25 for token in text.split()):
            add("compound_layout", "review", field, "核对德语长复合词的实际字号、断行及栏目宽度")
        if ((locale=="en-GB" and re.search(r"\b(?:color|center)\b", text,re.I)) or
                (locale=="en-US" and re.search(r"\b(?:colour|centre)\b", text,re.I))):
            add("regional_spelling", "review", field, "检查英美拼写、商标原文和本地表达")
        unexpected = []
        if locale.startswith("ru"):
            unexpected = HAN.findall(text)
        elif locale.startswith(("en", "de")):
            unexpected = HAN.findall(text) + CYRILLIC.findall(text)
        elif locale.startswith("zh"):
            unexpected = CYRILLIC.findall(text)
        if unexpected:
            # Minority foreign words may be legitimate brand or model names.
            majority = len(unexpected) > sum(c.isalpha() for c in text) / 2
            add("wrong_script", "error" if majority else "review", field,
                "出现其他语言字符；核对源语言漏译及应保留的品牌、型号专名")
        if CLAIMS.search(text):
            add("claim_evidence_review", "review", field, "该性能、排名或保证用语须逐句对应当前 SKU 的证据及适用条件")
        if re.search(r"\d", text):
            add("number_evidence_review", "review", field, "核对数值、单位、包装/产品尺寸和适用变体；本地化不改变商品参数")

    title = copy.get("title", "")
    if isinstance(title, str) and title.strip() and locale.startswith("ru") and not CYRILLIC.search(title):
        add("missing_local_category", "error", "title", "俄语商品标题需要可识别的俄语品类词，品牌和型号可保留原文")
    if isinstance(title, str) and title.strip() and locale.startswith("zh") and not HAN.search(title):
        add("missing_local_category", "review", "title", "核对中文标题是否需要补充本地品类词")

    for field, rule in (limits or {}).items():
        if not isinstance(rule, dict) or not visible_text(rule.get("source")) or not visible_text(rule.get("scope")):
            raise ValueError("文案硬长度规则必须附 source 和 scope")
        maximum = rule.get("max")
        if not isinstance(maximum, int) or isinstance(maximum, bool) or maximum <= 0:
            raise ValueError("文案 max 必须是正整数")
        for name, text in text_items({field: copy.get(field)}):
            if len(text) > maximum:
                add("source_limit_exceeded", "error", name, f"长度 {len(text)} 超过该入口上限 {maximum}；来源 {rule['source']}；范围 {rule['scope']}")
    return issues


def review_image_text(expected, observed=None):
    """Compare separate OCR transcripts. A match never replaces visual approval."""
    def lines(values, name):
        if not isinstance(values,list) or not all(map(visible_text,values)):
            raise ValueError(f"{name} 应为按阅读顺序排列的非空文字数组。")
        return values
    target = lines(expected,"expected")
    if observed is None:
        return dict(status="needs_review", issues=["missing_ocr"], expected=target,
                    required_human_review=True)
    if not isinstance(observed,dict):
        raise ValueError("OCR 单图记录必须是对象。")
    confidence = observed.get("confidence")
    if confidence is not None and (type(confidence) not in (int,float) or not 0 <= confidence <= 1):
        raise ValueError("OCR confidence 必须为 0 到 1 之间的数值。")
    issues = []
    if confidence is None or confidence < 0.90:
        issues.append("low_or_unknown_confidence")
    overlay = lines(observed.get("overlay", []),"overlay")
    if "overlay" not in observed or overlay != target:
        issues.append("overlay_mismatch")
    original = lines(observed.get("original", []),"original")
    expected_original = lines(observed.get("expected_original", []),"expected_original")
    if ("original" in observed) != ("expected_original" in observed) or original != expected_original:
        issues.append("original_mismatch")
    if any(scan_copy(text)["hard"] for text in overlay):
        issues.append("overlay_placeholder")
    return dict(status="needs_review" if issues else "matched", issues=issues, expected=target,
                overlay=overlay, original=original, expected_original=expected_original,
                confidence=confidence, required_human_review=True)


def format_measurement(value, unit, locale):
    """Format an already verified quantity without converting its physical value."""
    profile = locale_profile(locale)
    if profile is None:
        raise ValueError("当前 locale 尚无数字格式配置")
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError("数值必须使用无千位分隔的十进制格式") from exc
    if not number.is_finite():
        raise ValueError("数值必须有限")
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    text = text.replace(".", profile["decimal_separator"])
    label = profile["units"].get(unit, unit)
    return f"{text}\u00a0{label}"


def prepare_copy(product, locale, channel, market=None, copy=None, limits=None, evidence=None, *,
                 image_text_override=None):
    """Build per-target copy and an explicit host review task.

    statuses: needs_copy, blocked, needs_review. Automated success never asserts
    idiomatic language or factual accuracy. The delivery host records its review.
    """
    locale = canonical_locale(locale)
    profile = locale_profile(locale)
    selected, provenance = selected_copy(product, locale, channel)
    if copy is not None:
        if not isinstance(copy, dict):
            raise ValueError("copy 需要是对象")
        extra = set(copy) - set(FIELDS) - {"name"}
        if extra or ("name" in copy and "title" in copy and copy["name"]!=copy["title"]):
            raise ValueError("终稿包含未知字段或冲突的标题别名 " + repr(sorted(extra)))
        selected = copy_fields(copy)
        provenance = {key: {"scope": "host_draft", "input_field": "name" if key=="title" and "title" not in copy else key} for key in selected}
    if image_text_override is not None:
        selected["image_text"] = deepcopy(image_text_override)
        provenance["image_text"] = {"scope":"target.images", "input_field":"image_text"}
    issues = validate_copy(selected, locale, limits)
    ledger = scope_evidence({} if evidence is None else evidence,channel,locale,market)
    sources=scope_evidence({f"product.{i}":item for i,item in enumerate(product.get("evidence",[]))},
                           channel,locale,market)
    for default,item in sources.items():
        if item.get("topic") and item.get("source") and item.get("status") in ("confirmed","supported"):
            key = item.get("id",default)
            if not visible_text(key):
                raise ValueError("商品证据缺少有效编号")
            if key in ledger and validate_evidence({key:ledger[key]},product.get("sku")) != validate_evidence({key:item},product.get("sku")):
                raise ValueError(f"商品证据编号冲突 {key}")
            ledger[key] = item
    # Legacy offer records may only supply the key, source and value.
    offers = {k:v for k,v in ledger.items() if v.get("topic",k)=="promotion_terms"
              and v.get("status","supported") in ("confirmed","supported")}
    ledger.update(validate_evidence(offers,product.get("sku")))
    claims = {}
    for name, text in text_items(selected):
        # Keys like "包装长" qualify values in the same attribute.
        try:
            subject = text
            if name.startswith("attributes."):
                key = name[len("attributes."):]
                raw = selected["attributes"].get(key)
                # JSON numbers have no regional grouping conventions. Format only
                # the measurement being checked, leaving the original copy intact.
                if type(raw) in (int, float):
                    text = number_text(raw,locale)
                subject = key + ": " + text
            matches = check_claims(subject,ledger,product.get("sku"),field=name,locale=locale)
            if name=='image_text[0]' and all(isinstance(x,str) for x in selected['image_text']):
                check_offer(' '.join(selected['image_text']),ledger,locale=locale)
            elif not name.startswith('image_text['):
                check_offer(subject,ledger,locale=locale)
            if matches:
                claims[name] = matches
        except ValueError as err:
            issues.append(dict(code="claim_mismatch",severity="error",field=name,message=str(err)))
    if profile is None:
        issues.append(dict(code="unsupported_locale", severity="error", field="locale", message="目标 locale 需要补充语言规则"))
    elif market and market not in profile["markets"]:
        issues.append(dict(code="market_locale_review", severity="review", field="locale", message="语言配置与目标市场不同，核对用户指定语言及当地表达"))
    missing = []
    if not visible_text(selected.get("title")):
        missing.append("missing_title")
    if not visible_text(selected.get("description")) and not (
            isinstance(selected.get("bullets"),list) and any(map(visible_text,selected["bullets"]))):
        missing.append("missing_body")
    status = "blocked" if any(v["severity"] == "error" for v in issues) else "needs_copy" if missing else "needs_review"
    source_links = sorted({str(v[key]) for v in sources.values() for key in ("source", "url", "source_url") if str(v.get(key, "")).startswith(("https://", "http://"))})
    return dict(
        sku=product.get("sku"), locale=locale, channel=channel, market=market, status=status,
        copy=selected, provenance=provenance, issues=issues,
        gaps=missing + sorted({v["code"] for v in issues if v["severity"] == "error"}),
        counts={name: len(text) for name, text in text_items(selected)},
        layout_counts={name:layout_count(text,locale) for name,text in text_items(selected)} if profile else {},
        claim_evidence=claims, claim_sources=ledger,
        source_links=source_links, source_records=list(sources.values()),
        review={"required": ["linguistic", "factual", "platform"], "status": "pending", "observations": {},
                "instruction": "记录用词与语法、逐句商品证据及目标图位限制的具体观察后交付。字符计数和脚本检测只提供检查依据。"},
        brief={"target": {"locale": locale, "channel": channel, "market": market}, "guidance": profile,
               "facts": deepcopy(product.get("common", {})),
               "channel_facts": deepcopy(product.get("channels", {}).get(channel, {}).get("common", {})),
               "source_texts": deepcopy(product.get("localized", {})),
               "evidence": deepcopy(list(sources.values())),
               "requirements": ["先选准确本地品类词，再写本 SKU 已核实卖点", "图中文字逐图对应实际画面与可见产品",
                                "款号、尺寸、电压、认证和到手数量按原资料核对", "输出标题、要点、详情、图中文字、属性与关键词；资料不足的字段写入稿外缺口",
                                "检查目标语言语序、词形、标点和单位；说明事实来源"]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", type=Path, required=True)
    parser.add_argument("--locale", required=True)
    parser.add_argument("--sku", help="多款文件中的目标 SKU")
    parser.add_argument("--evidence", type=Path, help="当前 SKU 可用的证据对象 JSON")
    parser.add_argument("--channel", required=True)
    parser.add_argument("--market")
    parser.add_argument("--ocr", type=Path, help="仅单图模式。传入单图的分区 OCR 转录 JSON")
    parser.add_argument("--copy", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from product_data import load_products
    products = load_products(args.product)
    selected = [p for p in products if args.sku is None or p["sku"] == args.sku]
    if len(selected) != 1:
        raise ValueError("商品输入必须唯一匹配，请使用 --sku 指定目标")
    product = selected[0]
    evidence = json.loads(args.evidence.read_text(encoding="utf-8-sig")) if args.evidence else {}
    draft = json.loads(args.copy.read_text(encoding="utf-8-sig")) if args.copy else None
    if args.copy and (not isinstance(draft,dict) or not draft):
        raise ValueError("请提交非空的文案对象")
    result = prepare_copy(product, args.locale, args.channel, args.market, draft, evidence=evidence)
    if args.ocr:
        observed = json.loads(args.ocr.read_text(encoding="utf-8-sig"))
        result["image_text_review"] = review_image_text(result["copy"].get("image_text",[]), observed)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result["status"], args.out)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as err:
        raise SystemExit(str(err))
