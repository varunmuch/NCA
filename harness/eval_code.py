#!/usr/bin/env python3
"""
Code scorecard for CareerIntel-Engine: the deterministic half of the code
evaluator. No model calls; every number comes from a tool.

  python3 harness/eval_code.py                     # print the scorecard
  python3 harness/eval_code.py --save base-abc123  # save harness/scores/<label>.json
  python3 harness/eval_code.py --gate base-abc123  # compare with a saved card; exit 1 = reject
  python3 harness/eval_code.py --quick             # skip slow checks (frontend build, coverage)

It's a ratchet, not a bar: this is a brownfield repo, so lint counts don't
have to be zero, they only must not go up. Some checks are absolute:
failing tests and broken repo invariants always reject.

Success is quiet. With --gate, a passing run prints one line; a failing
run prints every reason, so the agent that reads it can fix them.
"""

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import RUNS, cap, tree_fingerprint  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BACKEND, FRONTEND = ROOT / "backend", ROOT / "frontend"
SCORES = ROOT / "harness" / "scores"
PY = str(BACKEND / ".venv" / "bin" / "python") if (BACKEND / ".venv" / "bin" / "python").exists() else sys.executable

# Lint rules that usually mean a real bug, not style.
RUFF_RULES = "F,B,E9,ASYNC,S"
MAX_FILE_LINES = 800


def run(cmd: list[str], cwd: Path, env: dict | None = None, timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env={**os.environ, **(env or {})}, timeout=timeout)


def tool(name: str) -> str | None:
    venv = BACKEND / ".venv" / "bin" / name
    return str(venv) if venv.exists() else shutil.which(name)


# ---------------------------------------------------------------- backend

def backend_tests(coverage: bool) -> dict:
    # The suite needs no database, only these variables to be set.
    env = {"CIE_DATABASE_URL": os.environ.get("CIE_DATABASE_URL", "postgresql+asyncpg://x:y@127.0.0.1/none"),
           "CIE_AUTH_BRIDGE_SECRET": os.environ.get("CIE_AUTH_BRIDGE_SECRET", "test-only")}
    cmd = [PY, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

    if coverage:
        cmd += ["--cov=app", "--cov-report=json:/tmp/cie-cov.json"]

    Path("/tmp/cie-cov.json").unlink(missing_ok=True)
    out = run(cmd, BACKEND, env)
    text = out.stdout + out.stderr
    passed = int(m.group(1)) if (m := re.search(r"(\d+) passed", text)) else 0
    failed = sum(int(n) for n in re.findall(r"(\d+) (?:failed|error)", text))
    result = {"passed": passed, "failed": failed if out.returncode else 0}

    if out.returncode and not failed:
        result["failed"] = 1  # collection or setup error

    if result["failed"]:
        result["output"] = "\n".join(text.splitlines()[-25:])

    if coverage and Path("/tmp/cie-cov.json").exists():
        result["coverage"] = round(json.loads(Path("/tmp/cie-cov.json").read_text())["totals"]["percent_covered"], 1)

    return result


def ruff() -> dict:
    exe = tool("ruff")

    if not exe:
        return {"skipped": "ruff not installed (pip install ruff)"}

    out = run([exe, "check", "--select", RUFF_RULES, "--output-format", "json", "app", "scripts"], BACKEND)
    findings = json.loads(out.stdout or "[]")
    return {"count": len(findings), "findings": [f"{Path(f['filename']).relative_to(ROOT)}:{f['location']['row']} {f['code']} {f['message']}" for f in findings]}


def bandit() -> dict:
    exe = tool("bandit")

    if not exe:
        return {"skipped": "bandit not installed (pip install bandit)"}

    out = run([exe, "-q", "-r", "app", "-ll", "-f", "json"], BACKEND)
    results = json.loads(out.stdout or '{"results": []}')["results"]
    return {"count": len(results), "findings": [f"backend/{r['filename']}:{r['line_number']} {r['issue_severity']} {r['test_id']} {r['issue_text']}" for r in results]}


def complexity() -> dict:
    exe = tool("radon")

    if not exe:
        return {"skipped": "radon not installed (pip install radon)"}

    data = json.loads(run([exe, "cc", "app", "-j", "-n", "D"], BACKEND).stdout or "{}")
    hot = [f"backend/{path}:{block['lineno']} {block['name']} ({block['rank']}{block['complexity']})"
           for path, blocks in data.items() if isinstance(blocks, list) for block in blocks]
    return {"count": len(hot), "findings": sorted(hot)}


def big_files() -> dict:
    files = [p for p in [*BACKEND.glob("app/**/*.py"), *FRONTEND.glob("src/**/*.ts*")] if "node_modules" not in p.parts]
    big = sorted(f"{p.relative_to(ROOT)} ({n} lines)" for p in files if (n := len(p.read_text(errors="ignore").splitlines())) > MAX_FILE_LINES)
    return {"count": len(big), "findings": big}


# ---------------------------------------------------------- repo invariants

def _routes(tree: ast.Module, router: str):
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and getattr(dec.func.value, "id", None) == router:
                    yield node, (ast.literal_eval(dec.args[0]) if dec.args else "")


def invariants() -> dict:
    """Rules from CLAUDE.md that code can check. Each one protects students."""
    broken = []

    # 1. Every student route resolves the student server-side.
    for file, dep in (("app/api/student_routes.py", "Student"), ("app/api/staff_routes.py", "Staff")):
        tree = ast.parse((BACKEND / file).read_text())
        for fn, path in _routes(tree, "router"):
            defaults = [ast.unparse(d) for d in [*fn.args.defaults, *[d for d in fn.args.kw_defaults if d]]]
            if dep not in defaults:
                broken.append(f"backend/{file}:{fn.lineno} route {path} ({fn.name}) has no `= {dep}` dependency")

            # 2. Student routes never take a student ID from the URL.
            if file.endswith("student_routes.py") and "{student_id}" in path:
                broken.append(f"backend/{file}:{fn.lineno} route {path} takes a student ID from the URL")

    # 3. Auth endpoints in main.py check the bridge secret.
    main = ast.parse((BACKEND / "app/main.py").read_text())
    for fn, path in _routes(main, "app"):
        if path.startswith("/api/") and "require_auth_bridge" not in ast.unparse(fn):
            broken.append(f"backend/app/main.py:{fn.lineno} {path} doesn't call require_auth_bridge")

    # 4. Staff code never reads chat message text. Counting messages and
    #    reading their timestamps (activity) is fine; content is not.
    staff = (BACKEND / "app/services/staff_service.py").read_text()
    for i, line in enumerate(staff.splitlines(), 1):
        if re.search(r"Message\.(content|meta\w*|text|summary)\b|select\(\s*(Message|Conversation\w*)\s*[,)]", line):
            broken.append(f"backend/app/services/staff_service.py:{i} staff code reads chat content: {line.strip()[:80]}")

    # 5. Frontend: no raw HTML, no server-only module in client components.
    for path in FRONTEND.glob("src/**/*.tsx"):
        text = path.read_text(errors="ignore")
        rel = path.relative_to(ROOT)
        if "dangerouslySetInnerHTML" in text:
            broken.append(f"{rel} uses dangerouslySetInnerHTML")
        if text.lstrip().startswith(('"use client"', "'use client'")) and re.search(r"cie-server|CIE_AUTH_BRIDGE_SECRET", text):
            broken.append(f"{rel} is a client component that touches the bridge secret or cie-server")

    # 6. Migrations form one chain.
    revisions, downs = {}, []
    for path in sorted((BACKEND / "alembic/versions").glob("*.py")):
        text = path.read_text()
        rev = re.search(r"^revision[^=]*=\s*['\"]([^'\"]+)", text, re.M)
        down = re.search(r"^down_revision[^=]*=\s*['\"]([^'\"]+)", text, re.M)
        if rev:
            revisions[rev.group(1)] = path.name
            downs.append(down.group(1) if down else None)
    heads = set(revisions) - set(downs)
    if len(heads) > 1:
        broken.append(f"alembic has {len(heads)} heads: {', '.join(sorted(heads))}")

    # 7. The safety net and grounding stay wired into the counselor.
    counselor = (BACKEND / "app/services/counselor_service.py").read_text()
    for needed in ("missing_help", "grounding"):
        if needed not in counselor:
            broken.append(f"counselor_service.py no longer references `{needed}`")

    return {"count": len(broken), "findings": broken}


# ---------------------------------------------------------------- frontend

def frontend(quick: bool) -> dict:
    if not (FRONTEND / "node_modules").exists():
        return {"skipped": "frontend/node_modules missing (npm ci)"}

    result = {}
    tsc = run(["npx", "tsc", "--noEmit", "--pretty", "false"], FRONTEND)
    result["tsc_errors"] = len(re.findall(r"error TS\d+", tsc.stdout))
    result["tsc_findings"] = [line for line in tsc.stdout.splitlines() if "error TS" in line][:30]

    eslint = run(["npx", "eslint", "-f", "json", "src"], FRONTEND)
    try:
        files = json.loads(eslint.stdout or "[]")
        result["eslint_errors"] = sum(f["errorCount"] for f in files)
        result["eslint_findings"] = [f"{Path(f['filePath']).relative_to(ROOT)}:{m['line']} {m.get('ruleId')} {m['message']}"
                                     for f in files for m in f["messages"] if m["severity"] == 2][:30]
    except json.JSONDecodeError:
        result["eslint_errors"], result["eslint_findings"] = 1, [eslint.stderr[-500:]]

    if not quick:
        build = run(["npm", "run", "build"], FRONTEND, timeout=1200)
        result["build_ok"] = build.returncode == 0
        if not result["build_ok"]:
            result["build_output"] = "\n".join((build.stdout + build.stderr).splitlines()[-25:])

    return result


# ------------------------------------------------------------------ gate

def scorecard(quick: bool) -> dict:
    return {
        "tests": backend_tests(coverage=not quick and run([PY, "-c", "import pytest_cov"], BACKEND).returncode == 0),
        "invariants": invariants(),
        "ruff": ruff(),
        "bandit": bandit(),
        "complexity": complexity(),
        "big_files": big_files(),
        "frontend": frontend(quick),
    }


def gate(base: dict, new: dict) -> tuple[list[str], list[str]]:
    """(reasons to reject, warnings)."""
    reject, warn = [], []

    if new["tests"]["failed"]:
        reject.append(f"{new['tests']['failed']} backend test(s) failing:\n" + "\n".join(new["tests"].get("output", "").splitlines()[-12:]))
    if new["tests"]["passed"] < base["tests"]["passed"]:
        reject.append(f"fewer tests pass ({base['tests']['passed']} -> {new['tests']['passed']}); were tests deleted?")
    if new["invariants"]["count"]:
        reject += [f"invariant: {f}" for f in new["invariants"]["findings"]]

    for key, hard in (("ruff", True), ("bandit", True), ("complexity", False), ("big_files", False)):
        before, after = base.get(key, {}), new.get(key, {})
        if "count" in before and "count" in after and after["count"] > before["count"]:
            added = sorted(set(after["findings"]) - set(before["findings"]))
            msg = f"{key}: {before['count']} -> {after['count']}\n  " + "\n  ".join(added[:20])
            (reject if hard else warn).append(msg)

    old_cov, new_cov = base["tests"].get("coverage"), new["tests"].get("coverage")
    if old_cov is not None and new_cov is not None and old_cov - new_cov > 1.0:
        reject.append(f"coverage dropped {old_cov}% -> {new_cov}%")

    bf, nf = base.get("frontend", {}), new.get("frontend", {})
    for key in ("tsc_errors", "eslint_errors"):
        if key in bf and key in nf and nf[key] > bf[key]:
            reject.append(f"frontend {key}: {bf[key]} -> {nf[key]}\n  " + "\n  ".join(nf.get(key.replace("errors", "findings"), [])[:20]))
    if nf.get("build_ok") is False:
        reject.append("frontend build fails:\n" + nf.get("build_output", ""))

    return reject, warn


def summary(card: dict) -> str:
    def val(section, key="count"):
        return card[section].get("skipped") and "skipped" or card[section].get(key)

    fe = card["frontend"]
    lines = [
        f"tests        {card['tests']['passed']} passed, {card['tests']['failed']} failed"
        + (f", coverage {card['tests']['coverage']}%" if "coverage" in card["tests"] else ""),
        f"invariants   {card['invariants']['count']} broken",
        f"ruff ({RUFF_RULES})  {val('ruff')}",
        f"bandit (med+) {val('bandit')}",
        f"complexity D+ {val('complexity')}",
        f"files > {MAX_FILE_LINES} lines {card['big_files']['count']}",
        "frontend     " + (fe["skipped"] if "skipped" in fe else
                           f"tsc {fe['tsc_errors']} errors, eslint {fe['eslint_errors']} errors"
                           + (f", build {'ok' if fe['build_ok'] else 'FAILS'}" if "build_ok" in fe else "")),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--save", metavar="LABEL")
    parser.add_argument("--gate", metavar="BASELINE")
    parser.add_argument("--quick", action="store_true", help="skip coverage and the frontend build")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    card = scorecard(args.quick)

    if args.save:
        SCORES.mkdir(parents=True, exist_ok=True)
        (SCORES / f"{args.save}.json").write_text(json.dumps(card, indent=2))

    if args.gate:
        base_path = SCORES / f"{args.gate}.json"
        if not base_path.exists():
            sys.exit(f"No baseline at {base_path}; run with --save {args.gate} on the base commit first.")
        reject, warn = gate(json.loads(base_path.read_text()), card)
        RUNS.mkdir(parents=True, exist_ok=True)
        # Stamped with the exact code it judged; harness/mem.py refuses to
        # record a task as done unless this says PASS for the current tree.
        (RUNS / "last-gate.json").write_text(json.dumps({"verdict": "REJECT" if reject else "PASS", "baseline": args.gate,
                                                         "fingerprint": tree_fingerprint(), "quick": args.quick}))
        if not reject and not warn:
            print("code gate: PASS")
            return
        text = "\n".join([f"code gate: {'REJECT' if reject else 'PASS with warnings'}",
                          *[f"- {r}" for r in reject], *[f"- (warning) {w}" for w in warn]])
        print(cap(text, max_lines=30, max_chars=3000, spill="gate-last.txt"))
        sys.exit(1 if reject else 0)

    print(cap(json.dumps(card, indent=2), 60, 6000, spill='scorecard.json') if args.json else summary(card))


if __name__ == "__main__":
    main()
