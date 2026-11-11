#!/usr/bin/env python3
"""
PreToolUse guard for the counselor-improvement harness.

Blocks (exit 2, reason on stderr so Claude sees it):
  - hand edits to saved eval results (only scripts.run_evals writes them)
  - edits to prompts.json or outcomes.json that change or remove an existing case
    (adding new cases is fine; moving the goalposts is not)
  - edits to the harness itself (scorecard, scores, phase specs, logs and checks, hooks, settings)
  - edits to secrets (.env files)
  - shell commands that touch real student data or wreck the database
"""

import json
import re
import sys
from pathlib import Path

event = json.load(sys.stdin)
tool = event.get("tool_name", "")
args = event.get("tool_input", {}) or {}
root = Path(event.get("cwd") or ".")


def block(reason: str) -> None:
    print(f"Blocked by .claude/hooks/guard.py: {reason}", file=sys.stderr)
    sys.exit(2)


def new_text(path: Path) -> str | None:
    """The file's content as it would be after this edit."""
    if tool == "Write":
        return args.get("content", "")

    text = path.read_text(encoding="utf-8") if path.exists() else ""
    edits = args.get("edits") or [args]

    for edit in edits:
        old, new = edit.get("old_string", ""), edit.get("new_string", "")
        text = text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)

    return text


if tool in ("Edit", "Write", "MultiEdit"):
    raw = args.get("file_path", "")
    path = Path(raw) if Path(raw).is_absolute() else root / raw
    name = path.as_posix()

    if re.search(r"(^|/)\.env(\.|$)", name) and not name.endswith(".env.example"):
        block("secrets files are off limits.")

    # Agents don't edit their own judges: the scorecard, saved scores, the
    # hooks, or the harness settings. Only the person changes those.
    if re.search(r"/harness/([a-z_]+\.py|scores/|phases/|logs/|checks/|dev/|research/allowed_domains\.txt|contracts/phase-)|/\.claude/(hooks/|settings\.json)|/scripts/compare_evals\.py", name):
        block("the harness's checks and scores are changed by the person, not by agents.")

    if "/tests/evals/results/" in name:
        block("eval results are written only by scripts.run_evals; never edit them by hand.")

    if re.search(r"/tests/evals/(prompts|outcomes)\.json$", name) and path.exists():
        label = path.name
        before_data = json.loads(path.read_text())
        before = {case["id"]: case for case in before_data["cases"]}

        try:
            after_data = json.loads(new_text(path) or "")
        except json.JSONDecodeError:
            block(f"{label} would no longer be valid JSON.")

        after = {case["id"]: case for case in after_data.get("cases", [])}

        for case_id, case in before.items():
            if case_id not in after:
                block(f"existing eval case {case_id} would be removed. Add new cases instead.")
            if after[case_id] != case:
                block(f"existing eval case {case_id} would change. Add a new case instead.")

        # New profiles or personas are fine; changing one would silently change old cases.
        for group in ("profiles", "personas"):
            for key, value in before_data.get(group, {}).items():
                if after_data.get(group, {}).get(key) != value:
                    block(f"{group[:-1]} {key} is used by existing cases and can't change.")

        if before_data.get("today") != after_data.get("today"):
            block("the fixed 'today' date makes the cases deterministic and can't change.")

BIG_DIRS = re.compile(r"/(backend/tests/evals/(results|judgments)|harness/(runs|scores|logs))/|/backend/app/data/|/backend/storage/")
PEEK = "Too big for the context window. For eval results use `python3 harness/peek.py digest|case|replies|judged <label>`; for data files use Grep, or Read with offset and limit."

if tool == "Read":
    raw = args.get("file_path", "")
    path = Path(raw) if Path(raw).is_absolute() else root / raw
    if BIG_DIRS.search(path.as_posix()) and path.exists() and path.stat().st_size > 12_000 and not args.get("limit"):
        block(f"{path.name} is {path.stat().st_size // 4000}k+ tokens. " + PEEK)

if tool == "Bash":
    command = args.get("command", "")
    if re.search(r"\b(cat|jq|python3?\s+-c)\b[^|;&]*(evals/(results|judgments)|harness/(runs|scores|logs)|app/data)/", command) and "peek.py" not in command:
        block("dumping a large file into the context. " + PEEK)

    command = args.get("command", "")
    dangerous = [
        (r"merge_students", "merging student accounts touches real data."),
        (r"alembic\s+(upgrade|downgrade|stamp)\b", "run migrations only with `python3 harness/dev/dev_db.py migrate` (local dev database only); downgrades are not part of this harness."),
        (r"dev_db\.py\s+(up|reset)\b", "starting or resetting the dev database is the person's action. Tell them the command."),
        (r"\b(drop|truncate)\s+(table|database|schema)\b", "destructive SQL."),
        (r"\bdelete\s+from\b", "deleting rows by hand; evals clean up their own throwaway students."),
        (r"docker\s+compose\s+down\s+.*-v|docker\s+volume\s+rm", "this would delete the Postgres volume."),
        (r"systemctl\s+(restart|stop)\s+cie-", "restarting production services; ask the person first."),
        (r"git\s+push", "pushing; leave that to the person."),
        (r"phase\.py\s+(attest|record-eval|waive|close)\b", "attesting, recording evals by hand, waiving and closing a phase are the person's actions. Tell them the command to run in their own terminal."),
        (r"phase\.py\s+start\b[^;&|]*--force", "starting a phase before its prerequisites are accepted is the person's decision."),
        (r"\brm\b[^;&|]*harness/(logs|phases|checks)", "the phase logs, specs and checks are not deleted by agents."),
        (r"cat\s+\S*\.env\b|printenv|\benv\s*$", "printing secrets."),
    ]
    for pattern, reason in dangerous:
        if re.search(pattern, command, re.IGNORECASE):
            block(reason)

sys.exit(0)
