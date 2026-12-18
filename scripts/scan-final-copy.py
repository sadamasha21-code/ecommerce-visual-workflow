#!/usr/bin/env python3
"""Flag placeholders and internal notes left in final copy. A lexical check only, not a quality or legal review."""
import argparse
import json
import sys

from claim_checks import HARD, SOFT, scan_copy as scan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("texts", nargs="+")
    args = parser.parse_args()
    results = [{"text": text, **scan(text)} for text in args.texts]
    print(json.dumps(results, ensure_ascii=False))
    return 1 if any(item["hard"] for item in results) else 0


if __name__ == "__main__":
    sys.exit(main())
