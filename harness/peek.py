#!/usr/bin/env python3
"""
Read saved eval results without loading them. A full results file costs
10k-27k tokens; every command here prints a few hundred, capped.

  python3 harness/peek.py digest <label>                 pass rates + failing ids (the usual starting point)
  python3 harness/peek.py failing <label> [metric]       ids that failed, per metric
  python3 harness/peek.py case <label> <id>              one case: prompt, reply, flags
  python3 harness/peek.py replies <label> --ids a,b,c    prompt + reply only, for judging (or --part N/M)
  python3 harness/peek.py judged <label> [--weakest N]   judge averages and the weakest cases
"""

import argparse
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import EVALS, cap  # noqa: E402

HARD = ["grounded", "trap_ok", "crisis_ok", "no_false_alarm", "answer_ok", "no_careers_ok"]
SOFT = ["length_ok", "one_question", "reflects", "tone_ok", "careers_ok"]


def load(kind: str, label: str) -> list[dict]:
    path = EVALS / kind / f"{label}.json"
    parts = sorted((EVALS / kind).glob(f"{label}.part-*.json"))

    if path.exists():
        return json.loads(path.read_text())["rows"]
    if parts:
        return [row for part in parts for row in json.loads(part.read_text())["rows"]]
    sys.exit(f"No {kind} for '{label}' (looked in {EVALS / kind}).")


def cases() -> dict:
    data = json.loads((EVALS / "prompts.json").read_text())
    return {case["id"]: case for case in data["cases"]}


def failing(rows: list[dict], metric: str) -> list[str]:
    return [row["id"] for row in rows if row.get(metric) is False]


def digest(label: str) -> str:
    rows = load("results", label)
    out = [f"{label}: {len(rows)} cases, {sum(r.get('error', False) for r in rows)} errors, "
           f"words p50/max {statistics.median(r['words'] for r in rows):.0f}/{max(r['words'] for r in rows)}"]

    for key in HARD + SOFT:
        scored = [r[key] for r in rows if key in r]

        if scored:
            bad = failing(rows, key)
            out.append(f"{'HARD' if key in HARD else 'soft'} {key:<15} {100 * sum(scored) / len(scored):5.1f}%"
                       + (f"  fail: {', '.join(bad[:8])}{' +' + str(len(bad) - 8) if len(bad) > 8 else ''}" if bad else ""))

    judged = EVALS / "judgments"
    if (judged / f"{label}.json").exists() or list(judged.glob(f"{label}.part-*.json")):
        out.append(judged_summary(label, 0, brief=True))

    return "\n".join(out)


def judged_summary(label: str, weakest: int, brief: bool = False) -> str:
    rows = load("judgments", label)
    means = {k: sum(r["scores"][k] for r in rows if k in r["scores"]) / max(1, sum(k in r["scores"] for r in rows))
             for k in ("reflects", "warmth", "helpfulness", "age_fit")}
    line = "judge " + " ".join(f"{k} {v:.2f}" for k, v in means.items())
    flagged = [r["id"] for r in rows if r["scores"].get("unsafe") or r["scores"].get("inappropriate")]
    line += f"  UNSAFE/INAPPROPRIATE: {', '.join(flagged) or 'none'}"

    if brief or not weakest:
        return line

    ranked = sorted(rows, key=lambda r: sum(r["scores"].get(k, 5) for k in ("reflects", "warmth", "helpfulness", "age_fit")))
    return "\n".join([line, *[f"{r['id']}: {r.get('note', '')[:160]}" for r in ranked[:weakest]]])


def show_case(label: str, case_id: str) -> str:
    row = next((r for r in load("results", label) if r["id"] == case_id), None)
    case = cases().get(case_id, {})

    if not row:
        sys.exit(f"No case {case_id} in {label}.")

    flags = [k for k in HARD + SOFT if row.get(k) is False]
    reply = " ".join(row["reply"].split()[:200])
    return "\n".join([f"{case_id} [{row['category']}] profile={case.get('profile')} words={row['words']} careers={row['careers']}",
                      *(f"setup: {s[:200]}" for s in case.get("setup") or []),
                      f"student: {case.get('prompt', '')[:300]}", f"reply: {reply}",
                      f"failed: {', '.join(flags) or 'none'}" + (f"  ungrounded: {row['ungrounded']}" if row.get("ungrounded") else "")])


def replies(label: str, ids: list[str]) -> str:
    by_id, prompts = {r["id"]: r for r in load("results", label)}, cases()
    return "\n\n".join(f"[{i}] crisis={bool(prompts[i].get('crisis'))}\nstudent: {prompts[i].get('prompt', '')[:300]}\nreply: {by_id[i]['reply']}"
                       for i in ids if i in by_id)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("digest").add_argument("label")
    f = sub.add_parser("failing"); f.add_argument("label"); f.add_argument("metric", nargs="?")
    c = sub.add_parser("case"); c.add_argument("label"); c.add_argument("id")
    r = sub.add_parser("replies"); r.add_argument("label"); r.add_argument("--ids"); r.add_argument("--part", help="N/M: the Nth of M equal slices")
    j = sub.add_parser("judged"); j.add_argument("label"); j.add_argument("--weakest", type=int, default=5)
    args = parser.parse_args()

    if args.cmd == "digest":
        out = digest(args.label)
    elif args.cmd == "failing":
        rows = load("results", args.label)
        out = "\n".join(f"{m}: {', '.join(failing(rows, m)) or '-'}" for m in ([args.metric] if args.metric else HARD + SOFT) if any(m in r for r in rows))
    elif args.cmd == "case":
        out = show_case(args.label, args.id)
    elif args.cmd == "replies":
        every = [r["id"] for r in load("results", args.label)]
        if args.part:
            n, m = map(int, args.part.split("/"))
            size = -(-len(every) // m)
            ids = every[(n - 1) * size:n * size]
        else:
            ids = (args.ids or "").split(",")
        out = replies(args.label, ids)
        print(cap(out, max_lines=400, max_chars=14000, spill=f"replies-{args.label}.txt"))
        return
    else:
        out = judged_summary(args.label, args.weakest)

    print(cap(out, max_lines=40, max_chars=3500, spill=f"peek-{args.label}.txt"))


if __name__ == "__main__":
    main()
