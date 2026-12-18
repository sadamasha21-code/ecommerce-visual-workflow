"""Validate a planner's evidence and pass only the selected frame to the renderer."""
import json
from functools import lru_cache
from pathlib import Path

from claim_checks import check_claims, scan_copy, scope_evidence, validate_evidence, visible_text
from commercial_checks import check_offer


@lru_cache(maxsize=1)
def _site_languages():
    path = Path(__file__).resolve().parent / "visual_batch" / "composition" / "locales.json"
    return {k:v[0] for k,v in json.loads(path.read_text(encoding="utf8")).items()}


def _site_scope(brief):
    market = brief["market"]
    locale = _site_languages().get(market)
    selected = brief.get("locale",locale)
    if not locale or not visible_text(selected) or selected.replace("_","-").casefold() != locale.casefold():
        raise ValueError("分镜语言地区与市场配置不符。")
    return locale, scope_evidence(brief["evidence"], brief["platform"], locale, market)


def required_text(obj, key):
    value = obj.get(key)
    if not visible_text(value):
        raise ValueError(f"分镜字段 {key} 需要非空文本。")
    return value.strip()


def validate_brief(brief, card, profile, roles):
    if not isinstance(brief, dict) or any(brief.get(k) != v for k, v in (
        ("sku",card["sku"]), ("platform",profile["id"]), ("market",profile["market"]))):
        raise ValueError("分镜与商品卡、站点不匹配。")
    required_text(brief, "style_lock")
    evidence = brief.get("evidence")
    frames = brief.get("frames")
    if not isinstance(evidence, dict) or not evidence or not isinstance(frames, dict) or set(frames) != set(roles):
        raise ValueError("分镜须包含证据账本，并为每个选中图位提供执行卡。")
    _, applicable = _site_scope(brief)
    for key, item in evidence.items():
        if not isinstance(item, dict):
            raise ValueError(f"证据 {key} 须包含 fact、source、status。")
        required_text(item, "fact")
        required_text(item, "source")
        if item.get("sku", card["sku"]) != card["sku"]:
            raise ValueError(f"证据 {key}.sku 与商品卡不符。")
        if item.get("status") in ("confirmed","supported"):
            validate_evidence({key:item},card["sku"])
        if not visible_text(item.get("status")):
            raise ValueError(f"证据 {key}.status 缺失。")
    for role, frame in frames.items():
        if not isinstance(frame, dict):
            raise ValueError(f"{role} 缺执行卡。")
        for key in ("name", "goal", "layout"):
            required_text(frame, key)
        ids = frame.get("evidence_ids")
        if not isinstance(ids, list) or not ids or any(not isinstance(i,str) or i not in evidence for i in ids):
            raise ValueError(f"{role} 引用了空白或不存在的证据。")
        if any(i not in applicable for i in ids):
            raise ValueError(f"{role} 证据不适用于本分镜渠道、市场或语言地区。")
        if any(evidence[i].get("status") not in {"confirmed", "supported", "visible"} for i in ids):
            raise ValueError(f"{role} 引用了待证或禁用事实。")
        copy = frame.get("final_copy", [])
        if not isinstance(copy, list) or any(not visible_text(line) or scan_copy(line)["hard"] for line in copy):
            raise ValueError(f"{role} 的 final_copy 需为逐条终稿的数组。")
        if copy and not any(evidence[i]["status"] in {"confirmed", "supported"} for i in ids):
            raise ValueError(f"{role} 的广告文案缺少可支持的商品事实。")
        if "substitute" in frame:
            required_text(frame,"substitute")
    return dict(brief, evidence=applicable)


def apply_frame(recipe, brief, role):
    frame = brief["frames"][role]
    locale, applicable = _site_scope(brief)
    if any(key not in applicable for key in frame["evidence_ids"]):
        raise ValueError(f"{role} 证据不适用于本分镜渠道、市场或语言地区。")
    evidence = {key:applicable[key] for key in frame["evidence_ids"]}
    topic = recipe.get("evidence_topic")
    if topic and not frame.get("substitute") and not any(
        item.get("topic")==topic and item["status"] in {"confirmed","supported"} for item in evidence.values()
    ):
        raise ValueError(f"{role} 缺 {topic} 事实；提供依据，或用 substitute 说明有新增信息的替代图型。")
    wording = list(frame.get("final_copy", []))
    offers = validate_evidence({k:v for k,v in evidence.items() if v.get("topic",k)=="promotion_terms"
                                and v.get("status") in ("confirmed","supported")}, brief["sku"])
    # Keep field boundaries. A number in the layout must not borrow a unit from the next field.
    for line in [*wording, frame["name"], frame["goal"], frame["layout"], brief["style_lock"]]:
        check_claims(line, evidence, brief.get("sku"), field=role, locale=locale)
    check_offer(' '.join(wording), offers, locale=locale)
    for line in [frame["name"], frame["goal"], frame["layout"], brief["style_lock"]]:
        check_offer(line, offers, locale=locale)
    # Copy is laid out by the host after image generation. The final QA compares that actual preview.
    return dict(recipe, name=frame["name"], goal=frame["goal"], layout=frame["layout"],
                evidence=evidence, style_lock=brief["style_lock"], final_copy=frame.get("final_copy",[]),
                substitute=frame.get("substitute"), text="制作无新增文字底图，保留商品原标识。")
