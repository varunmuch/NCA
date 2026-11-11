#!/usr/bin/env python3
"""
Phase runner. Each phase of the blueprint is ONE task: one contract, one
baseline, one set of checks, one set of evals, one report. Pass 1 builds a
working slice and stops; you go deep afterward.

Results and evals are logged separately and only this script writes them:
  harness/logs/phase-N/results.jsonl   check runs (code gate, repo checks)
  harness/logs/phase-N/evals.jsonl     eval runs (metrics against thresholds)
  harness/logs/phase-N/report.md       latest readable report
  harness/logs/phase-N/runs/<run>/     capped output of failing checks
  harness/logs/state.json              phase status, attestations, waivers
  harness/logs/dashboard.html          everything on one page

Agents run these (read and build):
  phase.py status [--brief]                one line per phase
  phase.py show N                          the phase spec
  phase.py start N                         baselines, contract, status=building
  phase.py check N [--quick] [--with-evals] [--only id,id]
  phase.py report N                        digest + report.md
  phase.py dashboard                       dashboard.html

A command check or eval that exits with code 3 shows as NOT BUILT: "not available here"
(the tool it needs does not exist yet, or the dev database is not running).

Only YOU run these (a hook blocks agents from running them):
  phase.py attest N CHECK --note "..."     confirm a manual condition
  phase.py record-eval N EVAL --metric k=v ... --note "..."
  phase.py waive N ID --reason "..."       accept a miss, on the record
  phase.py close N                         accept the phase (needs every gate green)
"""

import argparse
import glob
import hashlib
import html
import json
import os
import re
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import EVALS, LOGS, PHASES, ROOT, cap, git, tree_fingerprint  # noqa: E402

STATE = LOGS / "state.json"
OK = {"pass", "waived", "attested"}
LABEL = {"pass": "PASS", "fail": "FAIL", "blocked": "NOT BUILT", "pending": "PENDING", "waived": "WAIVED",
         "attested": "ATTESTED", "stale": "STALE", "notrun": "NOT RUN"}
ENV = {"CIE_DATABASE_URL": os.environ.get("CIE_DATABASE_URL", "postgresql+asyncpg://x:y@127.0.0.1/none"),
       "CIE_AUTH_BRIDGE_SECRET": os.environ.get("CIE_AUTH_BRIDGE_SECRET", "test-only")}


# ------------------------------------------------------------------ files

def specs() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(PHASES.glob("phase-*.json"))]


def ordered_specs() -> list[dict]:
    """In the recommended order (the `sequence` field), not numeric order."""
    return sorted(specs(), key=lambda s: (s.get("sequence", 100 + s["id"]), s["id"]))


def spec(n: int) -> dict:
    found = next((s for s in specs() if s["id"] == n), None)
    if not found:
        sys.exit(f"No phase {n}. Phases: {', '.join(str(s['id']) for s in specs())}")
    return found


def pdir(n: int) -> Path:
    path = LOGS / f"phase-{n}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {"phases": {}}


def save_state(state: dict) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1))


def pstate(state: dict, n: int) -> dict:
    return state["phases"].setdefault(str(n), {"status": "not_started", "attest": {}, "waive": {}})


def append(n: int, name: str, record: dict) -> None:
    with (pdir(n) / name).open("a") as handle:
        handle.write(json.dumps(record) + "\n")


def read(n: int, name: str) -> list[dict]:
    path = LOGS / f"phase-{n}" / name
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def latest(records: list[dict]) -> dict:
    return {r["id"]: r for r in records if r.get("kind") in ("check", "eval")}


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def sha() -> str:
    return git("rev-parse", "--short", "HEAD").strip() or "nogit"


def watch_hash(paths: list[str]) -> str:
    """Content hash of the files an eval depends on; a changed hash makes its last result stale."""
    digest = hashlib.sha1()
    for pattern in sorted(paths):
        for found in sorted(glob.glob(str(ROOT / pattern), recursive=True)):
            path = Path(found)
            files = [path] if path.is_file() else sorted(f for f in path.rglob("*") if f.is_file())
            for file in files:
                if file.stat().st_size < 3_000_000 and "__pycache__" not in file.parts:
                    digest.update(str(file.relative_to(ROOT)).encode() + file.read_bytes())
    return digest.hexdigest()[:12]


def exists(pattern: str) -> bool:
    return bool(glob.glob(str(ROOT / pattern), recursive=True))


# ----------------------------------------------------------------- checks

def read_files(pattern: str) -> list[str]:
    return [Path(f).read_text(errors="ignore") for f in glob.glob(str(ROOT / pattern), recursive=True) if Path(f).is_file()]


def run_shell(cmd: str, timeout: int) -> tuple[int, str]:
    try:
        out = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=timeout, env={**os.environ, **ENV})
        return out.returncode, (out.stdout + out.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def last_line(text: str) -> str:
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1][:160] if lines else ""


def needs_message(path: str) -> str:
    return "install packages first (cd frontend && npm ci)" if "node_modules" in path else f"not built yet: {path}"


def run_check(check: dict) -> tuple[str, str, str]:
    """(status, one-line detail, full output)."""
    kind = check["kind"]
    missing = [p for p in check.get("needs", []) if not exists(p)]

    if missing:
        return "blocked", needs_message(missing[0]), ""

    if kind == "file_exists":
        ok = exists(check["path"])
        return ("pass", check["path"], "") if ok else ("fail", f"missing {check['path']}", "")
    if kind == "file_absent":
        return ("fail", f"still exists: {check['path']}", "") if exists(check["path"]) else ("pass", "removed", "")
    if kind == "glob_min":
        count = len(glob.glob(str(ROOT / check["glob"]), recursive=True))
        return ("pass" if count >= check["min"] else "fail"), f"{count} found, need {check['min']}", ""
    if kind in ("contains", "not_contains"):
        texts = read_files(check["path"])
        if not texts:
            return "blocked", f"file not found: {check['path']}", ""
        hit = any(re.search(check["regex"], text, re.MULTILINE) for text in texts)
        good = hit if kind == "contains" else not hit
        return ("pass" if good else "fail"), (check.get("hint") or (f"{'missing' if kind == 'contains' else 'still has'}: {check['regex']}")) if not good else "ok", ""
    if kind == "command":
        code, out = run_shell(check["cmd"], check.get("timeout", 600))
        if code == 3:  # convention: exit 3 = not available here (not built yet, or the dev database is down)
            return "blocked", last_line(out) or "not available here", out
        return ("pass" if code == 0 else "fail"), last_line(out) or f"exit {code}", out
    if kind == "manual":
        return "pending", "", ""
    return "fail", f"unknown check kind {kind}", ""


def served_model() -> str:
    """The model the vLLM server is really serving (its Hugging Face path), so every eval record says which model it measured."""
    try:
        item = json.loads(urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=3).read())["data"][0]
        return str(item.get("root") or item.get("id") or "")
    except Exception:
        return ""


def vllm_up() -> bool:
    try:
        return b"cie-vl" in urllib.request.urlopen("http://127.0.0.1:8000/v1/models", timeout=3).read()
    except Exception:
        return False


def gate_metrics(metric_specs: list[dict], values: dict) -> tuple[bool, list[dict]]:
    gates, ok = [], True
    for m in metric_specs:
        value = values.get(m["name"])
        if "min" in m or "max" in m:
            good = value is not None and ("min" not in m or value >= m["min"]) and ("max" not in m or value <= m["max"])
            ok &= good
            gates.append({"metric": m["name"], "min": m.get("min"), "max": m.get("max"), "value": value, "ok": good})
    return ok, gates


def run_eval(evaluation: dict, label: str, state_phase: dict) -> dict:
    missing = [p for p in evaluation.get("needs", []) if not exists(p)]
    base = {"id": evaluation["id"], "title": evaluation["title"], "kind": "eval", "watch_hash": watch_hash(evaluation.get("watch", []))}
    if "vllm" in evaluation.get("services", []) and (model := served_model()):
        base["model"] = model

    if missing:
        return {**base, "status": "blocked", "detail": needs_message(missing[0]), "metrics": {}, "gates": []}
    if "vllm" in evaluation.get("services", []) and not vllm_up():
        return {**base, "status": "notrun", "detail": "model server down (127.0.0.1:8000)", "metrics": {}, "gates": []}

    cmd = evaluation["cmd"].format(label=label, baseline_evals=state_phase.get("baseline_evals") or "none", sha=sha())
    code, out = run_shell(cmd, evaluation.get("timeout", 3600))
    if code == 3:
        return {**base, "status": "blocked", "detail": last_line(out) or "not available here", "metrics": {}, "gates": []}
    values: dict = {}
    marker = next((line for line in reversed(out.splitlines()) if line.startswith("METRICS ")), None)

    if marker:
        try:
            values = json.loads(marker[len("METRICS "):])
        except json.JSONDecodeError:
            pass
    if evaluation["kind"] == "pass_fail":
        values["passed"] = 1.0 if code == 0 else 0.0
    if code != 0 and evaluation["kind"] != "pass_fail" and not values:
        return {**base, "status": "fail", "detail": last_line(out) or f"exit {code}", "metrics": {}, "gates": [], "_output": out}

    ok, gates = gate_metrics(evaluation["metrics"], values)
    failed = [g["metric"] for g in gates if not g["ok"]]
    return {**base, "status": "pass" if ok else "fail", "detail": "ok" if ok else "below gate: " + ", ".join(failed),
            "metrics": values, "gates": gates, "label": label, "_output": out}


# ------------------------------------------------------------------- view

def view(n: int) -> dict:
    sp, st = spec(n), load_state()
    ps = pstate(st, n)
    results, evals = latest(read(n, "results.jsonl")), latest(read(n, "evals.jsonl"))
    waive, attest = ps.get("waive", {}), ps.get("attest", {})
    checks = []

    for check in [{"id": "code_gate", "title": "Code gate: tests, lint, security scan, repo invariants", "kind": "builtin"}, *sp["checks"]]:
        rec = results.get(check["id"])
        if check["id"] in waive:
            status, detail = "waived", waive[check["id"]]["reason"]
        elif check["kind"] == "manual":
            note = attest.get(check["id"])
            status, detail = ("attested", note["note"]) if note else ("pending", check.get("prompt", ""))
        elif rec:
            status, detail = rec["status"], rec.get("detail", "")
        else:
            status, detail = "notrun", ""
        checks.append({**check, "status": status, "detail": detail, "ts": rec["ts"] if rec else None})

    evs = []
    for evaluation in sp.get("evals", []):
        rec = evals.get(evaluation["id"])
        if evaluation["id"] in waive:
            status, detail, metrics = "waived", waive[evaluation["id"]]["reason"], {}
        elif rec:
            status, detail, metrics = rec["status"], rec.get("detail", ""), rec.get("metrics", {})
            if evaluation["kind"] != "manual" and evaluation.get("watch") and rec.get("watch_hash") != watch_hash(evaluation["watch"]):
                status, detail = "stale", "code it measures changed since this run"
        else:
            status, detail, metrics = "notrun", "", {}
        evs.append({**evaluation, "status": status, "detail": detail, "metrics": metrics, "ts": rec["ts"] if rec else None, "model": (rec or {}).get("model", "")})

    required_ok = all(c["status"] in OK for c in checks if c.get("required", True)) and \
        all(e["status"] in ("pass", "waived") for e in evs if e.get("required", True))
    return {"spec": sp, "state": ps, "checks": checks, "evals": evs, "ready": required_ok}


def counts(items: list[dict]) -> str:
    required = [i for i in items if i.get("required", True)]
    return f"{sum(i['status'] in OK or i['status'] == 'pass' for i in required)}/{len(required)}"


# --------------------------------------------------------------- commands

def table(rows: list[tuple]) -> str:
    return "\n".join(f"  {a:<{max(len(r[0]) for r in rows)}}  {b:<9}  {c}" for a, b, c in rows)


def cmd_status(a) -> None:
    st = load_state()
    if a.brief:
        parts = [f"{s['id']}:{pstate(st, s['id'])['status']}" for s in ordered_specs()]
        print("Phases " + " ".join(parts))
        return
    print(f"{'Order':<6}{'Phase':<6}{'Name':<26}{'Status':<13}{'Checks':<9}{'Evals':<8}Last check")
    for sp in ordered_specs():
        v = view(sp["id"])
        runs = [r for r in read(sp["id"], "results.jsonl") if r.get("kind") == "run"]
        print(f"{sp.get('sequence', '-'):<6}{sp['id']:<6}{sp['name']:<26}{v['state']['status']:<13}{counts(v['checks']):<9}{counts(v['evals']) if v['evals'] else '-':<8}{runs[-1]['ts'] if runs else '-'}")


def cmd_show(a) -> None:
    sp = spec(a.n)
    out = [f"Phase {sp['id']}: {sp['name']}", sp["goal"], "", "Pass 1 (built by the agents):", *[f"  {i}. {t}" for i, t in enumerate(sp["tasks"], 1)],
           "", "Out of scope:", *[f"  - {t}" for t in sp.get("out_of_scope", [])], "", "Left for you (deep dive):", *[f"  - {t}" for t in sp["deep_dive"]],
           "", f"Starts after: {sp.get('after') or 'nothing'}; agents: {', '.join(sp['agents'])}"]
    print(cap("\n".join(out), 60, 6000, spill=f"phase-{a.n}-spec.txt"))


def render_contract(n: int) -> str:
    sp = spec(n)
    lines = [f"# Phase {n}: {sp['name']}", "", f"Goal: {sp['goal']}", "", "## Done when (all machine-checked unless marked manual)"]
    lines += [f"{i}. {c['title']}" + (" (manual: only the person can confirm)" if c["kind"] == "manual" else "") for i, c in enumerate(sp["checks"], 1)]
    lines += [f"{len(sp['checks']) + 1}. `python3 harness/phase.py check {n}` reports every required condition green, and the code gate passes.", ""]
    if sp.get("evals"):
        lines += ["## Evals that must pass", *[f"- {e['title']}: " + ", ".join(f"{m['name']} {'>=' + str(m['min']) if 'min' in m else '<=' + str(m['max'])}" for m in e['metrics'] if 'min' in m or 'max' in m) for e in sp["evals"]], ""]
    lines += ["## Pass 1 scope", *[f"- {t}" for t in sp["tasks"]], "", "## Out of scope", *[f"- {t}" for t in sp.get("out_of_scope", [])],
              "", "## Left for the person (deep dive)", *[f"- {t}" for t in sp["deep_dive"]], ""]
    return "\n".join(lines)


def accepted_counselor_baseline(st: dict) -> str:
    """After a phase is accepted, its last passing counselor-eval run is the baseline for later phases (so a model switch becomes the new normal)."""
    best = ("", "")
    for n, ps in st["phases"].items():
        if ps.get("status") != "accepted":
            continue
        for rec in read(int(n), "evals.jsonl"):
            label = rec.get("label", "")
            if rec.get("id") == "counselor_evals" and rec.get("status") == "pass" and label and (EVALS / "results" / f"{label}.json").exists():
                key = ps.get("accepted_at", "") + rec.get("ts", "")
                if key > best[0]:
                    best = (key, label)
    return best[1]


def cmd_start(a) -> None:
    sp, st = spec(a.n), load_state()
    ps = pstate(st, a.n)

    if ps["status"] in ("building", "built"):
        print(f"Phase {a.n} is already {ps['status']}; nothing to start. Baselines: code={ps.get('baseline_code')} evals={ps.get('baseline_evals')}")
        return

    pending = [p for p in sp.get("after", []) if pstate(st, p)["status"] != "accepted"]
    if pending and not a.force:
        sys.exit(f"Phase {a.n} starts after phase(s) {pending} are accepted. Accept them with `python3 harness/phase.py close <n>` (your command).")

    base = f"base-{sha()}-p{a.n}"
    subprocess.run([sys.executable, "harness/eval_code.py", "--save", base], cwd=ROOT, capture_output=True, text=True)
    labels = [p.stem for p in (EVALS / "results").glob("*.json")]
    numbered = [(int(m.group(1)), l) for l in labels if (m := re.fullmatch(r"phase(\d+)", l))]
    baseline_evals = accepted_counselor_baseline(st) or (max(numbered)[1] if numbered else (sorted(labels)[-1] if labels else ""))
    ps.update(status="building", started_at=now(), baseline_code=base, baseline_evals=baseline_evals, started_sha=sha())
    save_state(st)

    contract = ROOT / "harness" / "contracts" / f"phase-{a.n}.md"
    contract.parent.mkdir(parents=True, exist_ok=True)
    contract.write_text(render_contract(a.n))
    subprocess.run([sys.executable, "harness/mem.py", "state", f"task=Phase {a.n}: {sp['name']}", f"contract=phase-{a.n}", "stage=build",
                    f"baseline_code={base}", f"baseline_evals={ps['baseline_evals'] or 'none'}", f"next=work through pass-1 tasks; run phase.py check {a.n}"],
                   cwd=ROOT, capture_output=True, text=True)
    dirty = bool(git("status", "--porcelain", "--", ".", ":(exclude)harness/logs", ":(exclude)harness/contracts").strip())
    print(f"Phase {a.n} started. Contract: harness/contracts/phase-{a.n}.md\nBaselines: code={base}, evals={ps['baseline_evals'] or 'none'}"
          + ("\nNote: the working tree has uncommitted changes, so the code baseline includes them." if dirty else ""))


def cmd_check(a) -> None:
    sp, st = spec(a.n), load_state()
    ps = pstate(st, a.n)
    if ps["status"] == "not_started":
        sys.exit(f"Phase {a.n} has not started. Run: python3 harness/phase.py start {a.n}")
    if ps["status"] == "accepted":
        print(f"Phase {a.n} is accepted; checking anyway.")

    run, tree, commit = datetime.now().strftime("%Y%m%dT%H%M%S"), tree_fingerprint(), sha()
    only = set(a.only.split(",")) if a.only else None
    rdir = pdir(a.n) / "runs" / run
    stamp = {"ts": now(), "run": run, "phase": a.n, "sha": commit, "tree": tree}

    def log_check(check: dict, status: str, detail: str, output: str) -> None:
        append(a.n, "results.jsonl", {**stamp, "kind": "check", "id": check["id"], "title": check["title"], "status": status, "detail": detail[:200], "quick": a.quick})
        if output and status in ("fail", "blocked"):
            rdir.mkdir(parents=True, exist_ok=True)
            (rdir / f"{check['id']}.txt").write_text(output[-20000:])

    if not only or "code_gate" in only:
        base = ps.get("baseline_code", "")
        if not base or not (ROOT / "harness" / "scores" / f"{base}.json").exists():
            log_check({"id": "code_gate", "title": "Code gate"}, "blocked", "no code baseline; re-run start", "")
        else:
            out = subprocess.run([sys.executable, "harness/eval_code.py", "--gate", base] + (["--quick"] if a.quick else []), cwd=ROOT, capture_output=True, text=True)
            text = (out.stdout + out.stderr).strip()
            lines = text.splitlines()
            reason = next((l.lstrip("- ").strip() for l in lines[1:] if l.strip()), "") if out.returncode else "tests, lint, security and repo rules hold"
            log_check({"id": "code_gate", "title": "Code gate"}, "pass" if out.returncode == 0 else "fail", reason or (lines[0] if lines else "failed"), text)

    for check in sp["checks"]:
        if (only and check["id"] not in only) or check["kind"] == "manual" or (a.quick and check.get("slow")):
            continue
        status, detail, output = run_check(check)
        log_check(check, status, detail, output)

    ran_evals = False
    if a.with_evals:
        for evaluation in sp.get("evals", []):
            if evaluation["kind"] == "manual" or (only and evaluation["id"] not in only):
                continue
            label = f"p{a.n}-{commit}-{run[-6:]}"
            rec = run_eval(evaluation, label, ps)
            output = rec.pop("_output", "")
            append(a.n, "evals.jsonl", {**stamp, **rec})
            ran_evals = ran_evals or rec["status"] not in ("blocked", "notrun")
            if output and rec["status"] == "fail":
                rdir.mkdir(parents=True, exist_ok=True)
                (rdir / f"eval-{evaluation['id']}.txt").write_text(output[-20000:])

    v = view(a.n)
    st = load_state()
    ps = pstate(st, a.n)
    if v["ready"] and ps["status"] == "building":
        ps.update(status="built", built_at=now())
        save_state(st)
    elif not v["ready"] and ps["status"] == "built":
        ps["status"] = "building"
        save_state(st)

    summary = {c: sum(1 for i in v["checks"] if i["status"] == c) for c in LABEL}
    append(a.n, "results.jsonl", {**stamp, "kind": "run", "counts": {k: n for k, n in summary.items() if n}, "ready": v["ready"], "quick": a.quick, "evals_run": ran_evals})
    print(cap(render_digest(a.n, v), 48, 5000, spill=f"phase-{a.n}-check.txt"))
    if sp.get("evals") and not a.with_evals:
        print("Evals were not run. Add --with-evals to run and log them (counselor and agent evals need the model server; e2e needs the app running).")


def render_digest(n: int, v: dict) -> str:
    sp, ps = v["spec"], v["state"]
    rows = [(c["id"], LABEL[c["status"]], (c["detail"] or "")[:90]) for c in v["checks"]]
    out = [f"Phase {n}: {sp['name']}  [{ps['status']}]  checks {counts(v['checks'])}" + (f"  evals {counts(v['evals'])}" if v["evals"] else ""),
           "Results:", table(rows)]
    if v["evals"]:
        erows = []
        for e in v["evals"]:
            nums = ", ".join(f"{k}={val:g}" for k, val in e["metrics"].items() if isinstance(val, (int, float)))[:70]
            erows.append((e["id"], LABEL[e["status"]], (nums or (e["detail"] or "")[:70]) + (f"  [{e['model'].rsplit('/', 1)[-1]}]" if e.get("model") else "")))
        out += ["Evals:", table(erows)]
    out.append("Ready for your review: python3 harness/phase.py report %d" % n if v["ready"] else "Not ready yet.")
    return "\n".join(out)


def render_report(n: int, v: dict) -> str:
    sp, ps = v["spec"], v["state"]
    runs = [r for r in read(n, "results.jsonl") if r.get("kind") == "run"][-5:]
    md = [f"# Phase {n}: {sp['name']}", "", f"Status: **{ps['status']}** · generated {now()} · {sp['goal']}", "",
          f"## Results ({counts(v['checks'])} required conditions)", "", "| Condition | Status | Detail | Last run |", "| --- | --- | --- | --- |"]
    md += [f"| {c['title']} | {LABEL[c['status']]} | {(c['detail'] or '').replace('|', '/')[:120]} | {c['ts'] or ''} |" for c in v["checks"]]
    if v["evals"]:
        md += ["", f"## Evals ({counts(v['evals'])} required)", "", "| Eval | Status | Metrics vs gates | Model | Last run |", "| --- | --- | --- | --- | --- |"]
        for e in v["evals"]:
            specs_by = {m["name"]: m for m in next(x for x in sp["evals"] if x["id"] == e["id"])["metrics"]}
            cells = []
            for name, value in e["metrics"].items():
                g = specs_by.get(name, {})
                bound = f" (min {g['min']})" if "min" in g else f" (max {g['max']})" if "max" in g else " (tracked)"
                cells.append(f"{name} {value:g}{bound}" if isinstance(value, (int, float)) else f"{name} {value}")
            md.append(f"| {e['title']} | {LABEL[e['status']]} | {'; '.join(cells) or (e['detail'] or '')} | {e.get('model', '') or '-'} | {e['ts'] or ''} |")
    if runs:
        md += ["", "## Recent runs", "", *[f"- {r['ts']} (commit {r['sha']}){' quick' if r.get('quick') else ''}: " + ", ".join(f"{k} {n}" for k, n in r["counts"].items()) for r in runs]]
    md += ["", "## Pass 1 scope", *[f"- {t}" for t in sp["tasks"]], "", "## Left for you (deep dive)", *[f"- {t}" for t in sp["deep_dive"]]]
    if ps.get("attest"):
        md += ["", "## Your attestations", *[f"- {k}: {x['note']} ({x['ts']})" for k, x in ps["attest"].items()]]
    if ps.get("waive"):
        md += ["", "## Waived", *[f"- {k}: {x['reason']} ({x['ts']})" for k, x in ps["waive"].items()]]
    return "\n".join(md) + "\n"


def cmd_report(a) -> None:
    v = view(a.n)
    (pdir(a.n) / "report.md").write_text(render_report(a.n, v))
    print(cap(render_digest(a.n, v), 40, 4500, spill=f"phase-{a.n}-digest.txt"))
    print(f"Full report: harness/logs/phase-{a.n}/report.md")


def cmd_dashboard(a) -> None:
    esc = html.escape
    cards = []
    for sp in specs():
        v = view(sp["id"])
        status = v["state"]["status"]
        rows = "".join(f"<tr><td>{esc(c['title'])}</td><td><span class='b {c['status']}'>{LABEL[c['status']]}</span></td><td>{esc((c['detail'] or '')[:140])}</td><td>{esc(c['ts'] or '')}</td></tr>" for c in v["checks"])
        erows = ""
        for e in v["evals"]:
            history = [r for r in read(sp["id"], "evals.jsonl") if r.get("id") == e["id"] and r.get("metrics")][-5:]
            trend = " → ".join(", ".join(f"{k} {val:g}" for k, val in list(r["metrics"].items())[:2] if isinstance(val, (int, float))) for r in history)
            now_vals = ", ".join(f"{k} {val:g}" for k, val in e["metrics"].items() if isinstance(val, (int, float)))
            erows += f"<tr><td>{esc(e['title'])}</td><td><span class='b {e['status']}'>{LABEL[e['status']]}</span></td><td>{esc(now_vals or e['detail'] or '')}</td><td>{esc(trend)}</td></tr>"
        evals = f"<h4>Evals <small>{counts(v['evals'])}</small></h4><table><tr><th>Eval</th><th>Status</th><th>Latest metrics</th><th>Recent runs</th></tr>{erows}</table>" if v["evals"] else ""
        deep = "".join(f"<li>{esc(t)}</li>" for t in sp["deep_dive"])
        cards.append(f"<details {'open' if status in ('building', 'built') else ''}><summary><b>Phase {sp['id']}: {esc(sp['name'])}</b> <span class='b {status}'>{esc(status.replace('_', ' '))}</span> <small>results {counts(v['checks'])}</small></summary>"
                     f"<p>{esc(sp['goal'])}</p><h4>Results</h4><table><tr><th>Condition</th><th>Status</th><th>Detail</th><th>Last run</th></tr>{rows}</table>{evals}"
                     f"<h4>Left for you</h4><ul>{deep}</ul></details>")
    page = ("<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Phase dashboard</title>"
            "<style>:root{color-scheme:light dark;--bg:#fff;--fg:#1a1a1a;--mut:#666;--line:#ddd;--ok:#0a7d4f;--bad:#b3261e;--warn:#8a5a00;--info:#1f5fbf}"
            "@media(prefers-color-scheme:dark){:root{--bg:#161616;--fg:#eee;--mut:#aaa;--line:#333;--ok:#4cc38a;--bad:#ff8a80;--warn:#f0b44c;--info:#8ab4ff}}"
            "body{font:15px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg);max-width:960px;margin:0 auto;padding:24px}"
            "details{border:1px solid var(--line);border-radius:10px;padding:12px 16px;margin:12px 0}summary{cursor:pointer}"
            "table{border-collapse:collapse;width:100%;font-size:14px;margin:6px 0 10px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--mut);font-weight:600}"
            ".b{display:inline-block;padding:1px 8px;border-radius:10px;border:1px solid currentColor;font-size:12px;font-weight:600}"
            ".pass,.attested,.accepted,.built,.waived{color:var(--ok)}.fail{color:var(--bad)}.blocked,.pending,.stale,.notrun,.not_started{color:var(--mut)}.building{color:var(--info)}small{color:var(--mut)}</style>"
            f"<h1>Phase dashboard</h1><p><small>Generated {now()} from harness/logs. Results and evals are logged separately; only phase.py writes them.</small></p>{''.join(cards)}</html>")
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / "dashboard.html").write_text(page)
    print("Wrote harness/logs/dashboard.html (open it in a browser).")


def need_started(a) -> tuple[dict, dict]:
    st = load_state()
    ps = pstate(st, a.n)
    if ps["status"] == "not_started":
        sys.exit(f"Phase {a.n} has not started.")
    return st, ps


def known(a, ident: str) -> dict:
    sp = spec(a.n)
    item = next((x for x in [*sp["checks"], *sp.get("evals", [])] if x["id"] == ident), None)
    if not item:
        sys.exit(f"Unknown id '{ident}' in phase {a.n}.")
    return item


def cmd_attest(a) -> None:
    st, ps = need_started(a)
    item = known(a, a.check)
    if item["kind"] != "manual":
        sys.exit(f"'{a.check}' is checked by a command, not attested.")
    ps["attest"][a.check] = {"note": a.note, "ts": now()}
    save_state(st)
    print(f"Attested {a.check}.")


def cmd_record_eval(a) -> None:
    st, ps = need_started(a)
    item = known(a, a.eval)
    if item["kind"] != "manual":
        sys.exit(f"'{a.eval}' runs by command; use `check --with-evals`.")
    values = {}
    for pair in a.metric:
        key, _, value = pair.partition("=")
        values[key] = float(value)
    ok, gates = gate_metrics(item["metrics"], values)
    append(a.n, "evals.jsonl", {"ts": now(), "run": "manual", "phase": a.n, "sha": sha(), "tree": tree_fingerprint(), "kind": "eval", "id": a.eval, "title": item["title"],
                                "status": "pass" if ok else "fail", "detail": a.note or "recorded by hand", "metrics": values, "gates": gates, "source": "manual", "watch_hash": ""})
    print(("PASS" if ok else "FAIL") + f": {a.eval} {values}")


def cmd_waive(a) -> None:
    st, ps = need_started(a)
    known(a, a.id)
    ps["waive"][a.id] = {"reason": a.reason, "ts": now()}
    save_state(st)
    print(f"Waived {a.id}: {a.reason}")


def cmd_close(a) -> None:
    st, ps = need_started(a)
    check = argparse.Namespace(n=a.n, quick=False, with_evals=False, only=None)
    cmd_check(check)
    v = view(a.n)
    if not v["ready"]:
        sys.exit(f"Phase {a.n} is not ready to accept: see above. Run evals with --with-evals, attest manual items, or waive with a reason.")
    st = load_state()
    st["phases"][str(a.n)].update(status="accepted", accepted_at=now())
    save_state(st)
    (pdir(a.n) / "report.md").write_text(render_report(a.n, view(a.n)))
    subprocess.run([sys.executable, "harness/mem.py", "state", "stage=done"], cwd=ROOT, capture_output=True, text=True)
    print(f"Phase {a.n} accepted. Report: harness/logs/phase-{a.n}/report.md")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status"); s.add_argument("--brief", action="store_true"); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("show"); s.add_argument("n", type=int); s.set_defaults(fn=cmd_show)
    s = sub.add_parser("start"); s.add_argument("n", type=int); s.add_argument("--force", action="store_true"); s.set_defaults(fn=cmd_start)
    s = sub.add_parser("check"); s.add_argument("n", type=int); s.add_argument("--quick", action="store_true"); s.add_argument("--with-evals", action="store_true"); s.add_argument("--only"); s.set_defaults(fn=cmd_check)
    s = sub.add_parser("report"); s.add_argument("n", type=int); s.set_defaults(fn=cmd_report)
    s = sub.add_parser("dashboard"); s.set_defaults(fn=cmd_dashboard)
    s = sub.add_parser("attest"); s.add_argument("n", type=int); s.add_argument("check"); s.add_argument("--note", required=True); s.set_defaults(fn=cmd_attest)
    s = sub.add_parser("record-eval"); s.add_argument("n", type=int); s.add_argument("eval"); s.add_argument("--metric", action="append", default=[]); s.add_argument("--note", default=""); s.set_defaults(fn=cmd_record_eval)
    s = sub.add_parser("waive"); s.add_argument("n", type=int); s.add_argument("id"); s.add_argument("--reason", required=True); s.set_defaults(fn=cmd_waive)
    s = sub.add_parser("close"); s.add_argument("n", type=int); s.set_defaults(fn=cmd_close)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
