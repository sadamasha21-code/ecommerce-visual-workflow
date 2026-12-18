#!/usr/bin/env python3
"""Count copy lengths using the skill's internal layout convention, not platform rules."""
import argparse
import json


from localized_copy import layout_count


def count(text: str, language: str) -> int:
    return layout_count(text, language)["count"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=("zh", "en", "ru", "de", "zh-CN", "en-US", "en-GB", "en-SG", "ru-RU", "de-DE"), default="zh",
                        help="ru counts the trimmed string, including internal spaces, punctuation and newlines")
    parser.add_argument("texts", nargs="+")
    args = parser.parse_args()
    print(json.dumps([
        {"text": text, **layout_count(text, args.language)}
        for text in args.texts
    ], ensure_ascii=False))


if __name__ == "__main__":
    main()
