#!/usr/bin/env python3
"""
Scope hook for the source-researcher agent (registered in its frontmatter).
Exit 2 blocks the call and tells the agent why.

  - Write/Edit: only inside harness/research/proposals/
  - mcp__duckduckgo__fetch_content: https only, and only domains in harness/research/allowed_domains.txt;
    shortened ref:// links must be expanded first so the real address can be checked
  - mcp__duckduckgo__search: no email addresses or ID-like numbers in the query (no student data leaves the machine)
"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse

event = json.load(sys.stdin)
tool, args = event.get("tool_name", ""), event.get("tool_input", {}) or {}
root = Path(event.get("cwd") or ".")

DEFAULT_ALLOWED = [".gov", ".edu"]


def block(reason: str) -> None:
    print(f"Blocked by research_scope.py: {reason}", file=sys.stderr)
    sys.exit(2)


def allowed_domains() -> list[str]:
    path = root / "harness" / "research" / "allowed_domains.txt"
    if not path.exists():
        return DEFAULT_ALLOWED
    return [line.strip().lower() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


if tool in ("Write", "Edit", "MultiEdit"):
    raw = args.get("file_path", "")
    path = (Path(raw) if Path(raw).is_absolute() else root / raw).resolve()
    allowed = (root / "harness" / "research" / "proposals").resolve()
    if allowed not in path.parents:
        block("the research agent may write only inside harness/research/proposals/. It never edits code or data files.")

elif tool.endswith("__fetch_content"):
    url = str(args.get("url", "")).strip()
    if url.startswith("ref://"):
        block("shortened ref:// links can't be checked. Call expand_link first, then fetch the full address.")
    parts = urlparse(url)
    if parts.scheme != "https" or not parts.hostname:
        block("only https:// pages can be read.")
    host = parts.hostname.lower()
    if not any((host.endswith(rule) if rule.startswith(".") else host == rule or host.endswith("." + rule)) for rule in allowed_domains()):
        block(f"{host} is not on the allow-list (harness/research/allowed_domains.txt). Record it as a search lead only, never as a sourced fact. Only the person adds domains.")

elif tool.endswith("__search"):
    query = str(args.get("query", ""))
    if len(query) > 200:
        block("keep search queries under 200 characters.")
    if re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", query) or re.search(r"\b\d{6,}\b", query):
        block("a search query must never contain an email address or an ID-like number. Student data never goes into a web search.")

sys.exit(0)
