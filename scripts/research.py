"""Read approved composition research without treating competitor claims as SKU facts."""
import argparse
import json
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[1] / "references" / "market-research"


def load_record(relative):
    return json.loads((LIBRARY / relative).read_text(encoding="utf-8"))


def platform_record(index, platform):
    value = platform.strip().casefold()
    for key, entry in index["channels"].items():
        if value in {s.casefold() for s in [key, entry["name"]] + entry["aliases"]}:
            return load_record("platforms/" + key + ".json")
    raise ValueError("未知渠道。可以选择 " + "、".join(index["channels"]))


def find_category(index, category):
    if not isinstance(category, str):
        return None
    for rid, entry in index["categories"].items():
        if category.strip().casefold() in (rid.casefold(), entry["name"].casefold()):
            return rid
    return None


def lookup(index, platform, rid):
    channel = platform_record(index, platform)
    pair = next((r for r in channel["combinations"] if r["rid"] == rid), None)
    recipe = index["categories"][rid]
    if pair is None:
        return {"rid": rid, "platform": channel["channel"]["name"], "name": recipe["name"],
                "level": "本组合未取样", "same": [], "other": recipe["ids"], "hero": recipe["hero"],
                "seq": recipe["seq"], "check": recipe["check"], "question": recipe["question"],
                "edition": index["edition"]}
    return dict(pair, question=recipe["question"], edition=index["edition"])


def prepare_reference(platform, category, explicit=None):
    index = load_record("index.json")
    rid = find_category(index, explicit if explicit is not None else category)
    if rid is None:
        if explicit is not None:
            raise ValueError("未知研究子类。请使用目录中的 C 编号或完整子类名。")
        return None
    return lookup(index, platform, rid)


def run_query(args):
    index = load_record("index.json")
    if args.case:
        if args.category or args.platform:
            raise ValueError("--case 单独用于查样本。渠道和子类用于查构图。")
        if args.case in index.get("excluded", {}):
            result = index["excluded"][args.case]
        elif args.case in index["cases"]:
            result = load_record("cases.json")[args.case]
        else:
            raise ValueError("找不到样本编号 " + args.case)
    elif args.platform:
        channel = platform_record(index, args.platform)
        if args.category:
            reference = prepare_reference(args.platform, "", args.category)
            rid = reference["rid"]
            result = dict(reference, channel_scope=channel["channel"]["region"],
                          history=[r for r in channel["history"] if r["rid"] == rid])
        else:
            result = {"platform": channel["channel"], "combinations": [
                {k: row[k] for k in ("rid", "name", "level")} for row in channel["combinations"]]}
    elif args.category:
        rid = find_category(index, args.category)
        if rid is None:
            raise ValueError("找不到子类。不带参数可查看目录。")
        result = index["categories"][rid]
    else:
        result = {"edition": index["edition"], "channels": index["channels"],
                  "categories": {rid: row["name"] for rid, row in index["categories"].items()}}
    result = dict(result, research_scope=index["scope"])
    print(json.dumps(result, ensure_ascii=False, indent=2))


def arguments(parser):
    parser.add_argument("--platform", help="渠道名称或配置键")
    parser.add_argument("--category", help="C 编号或完整子类名")
    parser.add_argument("--case", help="查单个样本的图位观察及来源线索，公开版不附原图")
    parser.set_defaults(action=run_query)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    arguments(cli)
    try:
        run_query(cli.parse_args())
    except ValueError as error:
        cli.exit(2, str(error) + "\n")
