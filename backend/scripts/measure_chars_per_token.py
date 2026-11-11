"""
Measure characters per token for the served model on synthetic student-like
text (never real student data) and suggest the profile line.

Usage (from backend/, model served):
  .venv/bin/python -m scripts.measure_chars_per_token
  .venv/bin/python -m scripts.measure_chars_per_token --write infra-profile-name

--write NAME updates chars_per_token in infra/models/NAME.yaml (only on request).
"""

import argparse
import re
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.llm import MODELS_DIR, MODEL_NAME, VLLM_BASE_URL  # noqa: E402
from scripts.check_model import SAMPLE_TEXT, measure_chars_per_token  # noqa: E402


EXTRA = [
    "Hi! I'm Maya, a junior. I want to study computer science but my math grade is a B-.",
    "What's the difference between an associate degree and a bachelor's degree?",
    "I took AP Biology and Chemistry. Do colleges care about the SAT or the ACT more?",
    "My deadline for the FAFSA is in March and I don't know where to start.",
]


def write_profile(name: str, value: float) -> Path:
    path = MODELS_DIR / f"{name}.yaml"
    text = path.read_text(encoding="utf-8")
    new, count = re.subn(r"^chars_per_token:[^\n#]*?(\s*)(?=#|$)", lambda m: f"chars_per_token: {value}" + (m.group(1) or " "), text, flags=re.M)

    if count != 1:
        raise SystemExit(f"{path} has no single chars_per_token line")

    path.write_text(new, encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default=VLLM_BASE_URL)
    parser.add_argument("--model", default=MODEL_NAME)
    parser.add_argument("--write", metavar="PROFILE", help="write the value into infra/models/PROFILE.yaml")
    args = parser.parse_args(argv)

    text = " ".join([SAMPLE_TEXT, *EXTRA])

    try:
        with httpx.Client(timeout=60) as client:
            value = measure_chars_per_token(client, args.base_url.rstrip("/"), args.model, text)
    except httpx.HTTPError as exc:
        print(f"Model server not reachable: {exc}")
        return 3

    if not value:
        print("The server's /tokenize did not answer.")
        return 1

    print(f"chars per token: {value}")
    print(f"Suggested profile line:  chars_per_token: {value}")

    if args.write:
        print(f"Wrote {write_profile(args.write, value)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
