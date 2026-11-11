#!/usr/bin/env python3
"""
Every fact the app shows a student must come from somewhere. This checks that each entry in a
data file carries the fields that prove it. Exit 0 = pass, 1 = problems found, 3 = file not there yet.

  python3 harness/checks/sourced_data.py backend/app/data/deadlines.json --require title,source,url,as_of
  python3 harness/checks/sourced_data.py backend/app/data/career_resources.json --deep --require url,as_of
  python3 harness/checks/sourced_data.py backend/app/data/career_resources.json --deep --stale-days 90   (list only; always exits 0)

--deep walks nested files and checks every object that has a `url`. --stale-days lists entries with no as_of
or one older than N days, so a researcher knows what to re-check.

Rules: each required field is a non-empty string; `url` must start with http:// or https://;
`as_of` must look like YYYY-MM-DD or YYYY-MM. The file may be a list of entries, an object whose
first list of objects holds them, or an object of id -> entry.
"""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATE = re.compile(r"^\d{4}-\d{2}(-\d{2})?$")


def entries(data) -> list[dict]:
    if isinstance(data, list):
        return [e for e in data if isinstance(e, dict)]
    if isinstance(data, dict):
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(e, dict) for e in value):
                return value
        return [e for e in data.values() if isinstance(e, dict)]
    return []


def deep_entries(data) -> list[dict]:
    """Every object anywhere in the file that carries a `url`."""
    found = []
    if isinstance(data, dict):
        if isinstance(data.get("url"), str):
            found.append(data)
        for value in data.values():
            found += deep_entries(value)
    elif isinstance(data, list):
        for value in data:
            found += deep_entries(value)
    return found


def label(entry: dict, index: int) -> str:
    return str(entry.get("id") or entry.get("title") or entry.get("name") or entry.get("term") or entry.get("url") or f"#{index + 1}")[:48]


def parse_date(text: str) -> date | None:
    try:
        return datetime.strptime(text + ("-01" if len(text) == 7 else ""), "%Y-%m-%d").date()
    except ValueError:
        return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--require", default="", help="comma-separated field names")
    parser.add_argument("--deep", action="store_true", help="check every nested object that has a url")
    parser.add_argument("--stale-days", type=int, help="list entries with no as_of or older than N days; exits 0")
    parser.add_argument("--today", default="", help="override today's date (YYYY-MM-DD), for tests")
    args = parser.parse_args()
    if not args.require and args.stale_days is None:
        parser.error("--require is needed unless --stale-days is used")

    path = ROOT / args.path
    if not path.exists():
        print(f"{args.path} does not exist yet")
        sys.exit(3)

    try:
        loaded = json.loads(path.read_text())
        items = deep_entries(loaded) if args.deep else entries(loaded)
    except json.JSONDecodeError as error:
        print(f"{args.path} is not valid JSON: {error}")
        sys.exit(1)

    if not items:
        print(f"{args.path} has no entries")
        sys.exit(1)

    if args.stale_days is not None:
        today = parse_date(args.today) if args.today else date.today()
        stale = []
        for index, entry in enumerate(items):
            stamp = parse_date(str(entry.get("as_of", ""))) if entry.get("as_of") else None
            if stamp is None or (today - stamp).days > args.stale_days:
                stale.append(f"stale: {label(entry, index)} | {entry.get('url', 'no url')} | as_of={entry.get('as_of') or 'none'}")
        print("\n".join(stale[:40]))
        print(f"{len(stale)} of {len(items)} entries are stale or undated (older than {args.stale_days} days)" + (f"; showing 40" if len(stale) > 40 else ""))
        sys.exit(0)

    required, problems = [f for f in args.require.split(",") if f], []
    for index, entry in enumerate(items):
        name = label(entry, index)
        for field in required:
            value = entry.get(field)
            if not isinstance(value, str) or not value.strip():
                problems.append(f"{name}: missing {field}")
        if isinstance(entry.get("url"), str) and entry["url"].strip() and not entry["url"].startswith(("http://", "https://")):
            problems.append(f"{name}: url is not a web address")
        if isinstance(entry.get("as_of"), str) and entry["as_of"].strip() and not DATE.match(entry["as_of"]):
            problems.append(f"{name}: as_of must look like 2026-10-01")

    if problems:
        print(f"{len(items)} entries, {len(problems)} problem(s); first: {problems[0]}")
        sys.exit(1)
    print(f"{len(items)} entries, all sourced")


if __name__ == "__main__":
    main()
