#!/usr/bin/env python3
"""
Run the counselor evals and print only a digest. Everything else is
offloaded to harness/runs/<label>/stdout.txt (the observation formatter:
a long run becomes ~12 lines; a crash becomes one line, not a traceback).

  python3 harness/evalrun.py <label> [--only id1,id2]

Exit codes: 0 ran, 3 model server down, 4 the run itself failed.
"""

import argparse
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RUNS, ROOT, cap  # noqa: E402
from peek import digest  # noqa: E402


def vllm_up() -> bool:
    try:
        return b"cie-vl" in urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=3).read()
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--only")
    args = parser.parse_args()

    if not vllm_up():
        print("vLLM is down (no cie-vl at 127.0.0.1:8000). Nothing was run.")
        sys.exit(3)

    backend = ROOT / "backend"
    python = backend / ".venv" / "bin" / "python"
    cmd = [str(python if python.exists() else sys.executable), "-m", "scripts.run_evals", "--label", args.label]
    if args.only:
        cmd += ["--only", args.only]

    out = subprocess.run(cmd, cwd=backend, capture_output=True, text=True)
    folder = RUNS / args.label
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stdout.txt").write_text(out.stdout + "\n--- stderr ---\n" + out.stderr)

    if out.returncode:
        tail = (out.stderr or out.stdout).strip().splitlines()[-4:]
        print(cap(f"eval run FAILED (exit {out.returncode}); full log harness/runs/{args.label}/stdout.txt\n" + "\n".join(tail), 8, 900))
        sys.exit(4)

    text = digest(args.label)
    (folder / "digest.txt").write_text(text)
    print(text)


if __name__ == "__main__":
    main()
