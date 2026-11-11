#!/usr/bin/env python3
"""
A compact table of what the source-researcher found, so you can review without reading JSON.

  python3 harness/checks/proposals.py list [--since YYYY-MM-DD]

Each proposal file in harness/research/proposals/ holds a list of
{topic, data_file, change (new|update|unchanged|not_found), confidence, entry, evidence{url, retrieved_at, quote}}.
Nothing here changes a data file; applying a proposal is a separate, reviewed step.
"""

import argparse
import json
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[2]
FOLDER = ROOT / "harness" / "research" / "proposals"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=["list"])
    parser.add_argument("--since", default="")
    args = parser.parse_args()

    rows, counts = [], {}
    for path in sorted(FOLDER.glob("*.json")):
        if args.since and path.name[:10] < args.since:
            continue
        try:
            items = json.loads(path.read_text())
        except json.JSONDecodeError:
            rows.append((path.name, "(invalid JSON)", "", "", ""))
            continue
        for item in items if isinstance(items, list) else []:
            change = item.get("change", "?")
            counts[change] = counts.get(change, 0) + 1
            domain = urlparse(item.get("evidence", {}).get("url", "")).hostname or "no url"
            rows.append((path.name[:10], str(item.get("topic", ""))[:46], change, item.get("confidence", "?"), domain))

    if not rows:
        print("No proposals yet. Run /refresh-sources.")
        return
    print(f"{'date':<11}{'topic':<48}{'change':<11}{'conf':<8}source")
    for row in rows[:60]:
        print(f"{row[0]:<11}{row[1]:<48}{row[2]:<11}{row[3]:<8}{row[4]}")
    print("\n" + ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())) + (f"  (showing 60 of {len(rows)})" if len(rows) > 60 else ""))


if __name__ == "__main__":
    main()
