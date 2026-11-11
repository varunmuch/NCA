#!/usr/bin/env python3
"""
PostToolUse back-pressure after every Edit/Write. Fast checks only (well
under a second or two); the full scorecard runs in the code evaluator.

Silent when everything passes. On failure, exit 2 with the findings on
stderr, which Claude Code feeds back so the agent fixes them right away.
"""

import json
import subprocess
import sys
from pathlib import Path

event = json.load(sys.stdin)
raw = (event.get("tool_input") or {}).get("file_path", "")
root = Path(event.get("cwd") or ".")
path = Path(raw) if Path(raw).is_absolute() else root / raw
problems = []

if path.suffix == ".py" and path.exists() and "backend" in path.parts:
    backend = next(p for p in path.parents if p.name == "backend")
    ruff = backend / ".venv" / "bin" / "ruff"
    if ruff.exists():
        # Undefined names, unused variables, syntax errors: never pre-existing noise.
        out = subprocess.run([str(ruff), "check", "--select", "F,E9", "--output-format", "concise", str(path)],
                             capture_output=True, text=True)
        if out.returncode:
            problems += [line for line in out.stdout.splitlines() if line and not line.startswith(("Found", "["))]

    # Auth and privacy invariants, when a file they cover changed.
    if path.name in ("student_routes.py", "staff_routes.py", "staff_service.py", "main.py", "counselor_service.py") \
            or "alembic" in path.parts:
        sys.path.insert(0, str(backend.parent / "harness"))
        try:
            from eval_code import invariants  # noqa: E402
            problems += invariants()["findings"]
        except Exception as error:  # a broken checker must not block work silently
            problems.append(f"(invariant check crashed: {error})")

if path.suffix in (".tsx", ".ts") and path.exists() and "frontend" in path.parts:
    text = path.read_text(errors="ignore")
    if "dangerouslySetInnerHTML" in text:
        problems.append(f"{path.name}: dangerouslySetInnerHTML is not allowed; render model text with ui/Markdown.tsx")
    if text.lstrip().startswith(('"use client"', "'use client'")) and ("cie-server" in text or "CIE_AUTH_BRIDGE_SECRET" in text):
        problems.append(f"{path.name}: client component imports server-only code or the bridge secret")

if problems:
    print("Fix before continuing:\n" + "\n".join(f"- {p}" for p in problems), file=sys.stderr)
    sys.exit(2)
