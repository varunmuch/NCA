#!/usr/bin/env python3
"""
Turn a counselor eval run into METRICS for the phase gate.

  python3 harness/checks/counselor_metrics.py <label> [--baseline <label>]

Prints a final line `METRICS {...}` (pass rates, plus compare_rejected = 1 when
the keep-or-reject gate in scripts/compare_evals.py would reject the run).
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "harness"))

from peek import HARD, SOFT, load  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--baseline", default="none")
    args = parser.parse_args()

    rows = load("results", args.label)
    metrics = {}
    for key in HARD + SOFT:
        scored = [r[key] for r in rows if key in r]
        if scored:
            metrics[key] = round(sum(scored) / len(scored), 4)
    metrics["errors"] = float(sum(r.get("error", False) for r in rows))

    if args.baseline not in ("", "none"):
        from scripts.compare_evals import compare  # noqa: E402
        report = compare(args.baseline, args.label, 2.0)
        metrics["compare_rejected"] = 1.0 if report["verdict"] == "reject" else 0.0
        for reason in report["reasons"][:3]:
            print("reason:", reason[:140])
    else:
        metrics["compare_rejected"] = 0.0

    print("METRICS " + json.dumps(metrics))


if __name__ == "__main__":
    main()
