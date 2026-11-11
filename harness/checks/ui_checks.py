#!/usr/bin/env python3
"""
Deterministic UI structure checks for phase 1. Exit 0 = pass.

  python3 harness/checks/ui_checks.py nav-count --expect 4
  python3 harness/checks/ui_checks.py loading-coverage
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FRONT = ROOT / "frontend" / "src"


def nav_count(expect: int) -> int:
    text = (FRONT / "lib" / "navigation.ts").read_text()
    block = re.search(r"export const primaryNav[^=]*=\s*\[(.*?)\n\];", text, re.S)
    if not block:
        print("primaryNav array not found in navigation.ts")
        return 1
    count = len(re.findall(r"\bhref:", block.group(1)))
    print(f"primaryNav has {count} items, expected {expect}")
    return 0 if count == expect else 1


def loading_coverage() -> int:
    app = FRONT / "app" / "(app)"
    missing = []
    for page in sorted(app.rglob("page.tsx")):
        folder, covered = page.parent, False
        while True:
            if (folder / "loading.tsx").exists():
                covered = True
                break
            if folder == app:
                break
            folder = folder.parent
        if not covered:
            missing.append(str(page.parent.relative_to(app)) or ".")
    total = len(list(app.rglob("page.tsx")))
    print(f"{total - len(missing)}/{total} routes have a loading skeleton" + (f"; missing: {', '.join(missing[:6])}" if missing else ""))
    return 1 if missing else 0


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("nav-count").add_argument("--expect", type=int, required=True)
    sub.add_parser("loading-coverage")
    args = parser.parse_args()
    sys.exit(nav_count(args.expect) if args.cmd == "nav-count" else loading_coverage())


if __name__ == "__main__":
    main()
