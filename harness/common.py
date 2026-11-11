"""Shared helpers for the harness scripts. Stdlib only."""

import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "harness" / "runs"
MEMORY = ROOT / "harness" / "memory"
EVALS = ROOT / "backend" / "tests" / "evals"
PHASES = ROOT / "harness" / "phases"
LOGS = ROOT / "harness" / "logs"


def cap(text: str, max_lines: int = 30, max_chars: int = 3000, spill: str = "") -> str:
    """Keep what reaches the context window small. The full text goes to a
    file (`spill` is a name under harness/runs/) and the tail says where."""
    lines = text.splitlines()

    if len(lines) <= max_lines and len(text) <= max_chars:
        return text

    kept, size = [], 0
    for line in lines[:max_lines]:
        if size + len(line) > max_chars:
            break
        kept.append(line[:300])
        size += len(line) + 1

    note = f"... {len(lines) - len(kept)} more lines"

    if spill:
        RUNS.mkdir(parents=True, exist_ok=True)
        (RUNS / spill).write_text(text)
        note += f" in harness/runs/{spill} (read a slice with offset/limit, or narrow the query)"

    return "\n".join([*kept, note])


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True).stdout


def tree_fingerprint() -> str:
    """Identifies the exact code in the working tree: HEAD plus every change,
    including new files. The gate stamps it; `mem.py` checks it before it
    will record a task as done."""
    digest = hashlib.sha1(git("rev-parse", "HEAD").encode())
    digest.update(git("diff", "HEAD", "--", ".", ":(exclude)harness/runs", ":(exclude)harness/memory", ":(exclude)harness/scores").encode())

    for name in sorted(git("ls-files", "-o", "--exclude-standard").splitlines()):
        if name.startswith(("harness/runs/", "harness/memory/", "harness/scores/")) or name.endswith((".pyc", ".coverage")):
            continue
        path = ROOT / name
        if path.is_file() and path.stat().st_size < 2_000_000:
            digest.update(name.encode() + path.read_bytes())

    return digest.hexdigest()[:16]
