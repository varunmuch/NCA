#!/usr/bin/env python3
"""
Checks the agent tool contract (blueprint, Tool catalog) by reading the code,
never by trusting it. Exit 0 = pass, 3 = tools not built yet.

Convention the builders follow: every tool lives in backend/app/agent/tools/*.py:

    @tool(name="add_step", tier="T1", group="plan")
    async def add_step(ctx: ToolContext, args: AddStepArgs) -> ToolResult: ...

Rules enforced:
  - every tool declares a literal name and a tier in {T0, T1, T2}
  - tool names are unique
  - no tool's argument model has a student_id field (the server injects it)
  - the first parameter is `ctx`
  - at least --min tools exist
  - with --separate-staff: no tool name appears in both agent/tools and agent/staff_tools

  python3 harness/checks/tool_contract.py [--min 20] [--separate-staff]
"""

import argparse
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "backend" / "app" / "agent" / "tools"
STAFF = ROOT / "backend" / "app" / "agent" / "staff_tools"


def literal(call: ast.Call, key: str):
    for kw in call.keywords:
        if kw.arg == key and isinstance(kw.value, ast.Constant):
            return kw.value.value
    return None


def scan(folder: Path) -> tuple[list[dict], list[str]]:
    tools, problems = [], []
    for path in sorted(folder.glob("*.py")):
        tree = ast.parse(path.read_text())
        classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            deco = next((d for d in node.decorator_list if isinstance(d, ast.Call) and getattr(d.func, "id", getattr(d.func, "attr", "")) == "tool"), None)
            if deco is None:
                continue
            where = f"{path.name}:{node.lineno} {node.name}"
            name, tier = literal(deco, "name"), literal(deco, "tier")
            if not name:
                problems.append(f"{where}: tool has no literal name")
            if tier not in ("T0", "T1", "T2"):
                problems.append(f"{where}: tier must be 'T0', 'T1' or 'T2', got {tier!r}")
            params = [a.arg for a in node.args.args]
            if not params or params[0] != "ctx":
                problems.append(f"{where}: first parameter must be `ctx`")
            if len(node.args.args) > 1 and node.args.args[1].annotation is not None:
                model = ast.unparse(node.args.args[1].annotation)
                cls = classes.get(model)
                if cls is not None:
                    fields = [t.target.id for t in cls.body if isinstance(t, ast.AnnAssign) and isinstance(t.target, ast.Name)]
                    if "student_id" in fields:
                        problems.append(f"{where}: argument model {model} has a student_id field (the server must inject it)")
            tools.append({"name": name, "tier": tier, "file": path.name})
    return tools, problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min", type=int, default=1)
    parser.add_argument("--separate-staff", action="store_true")
    args = parser.parse_args()

    if not TOOLS.exists() or not list(TOOLS.glob("*.py")):
        print("no tools yet in backend/app/agent/tools/")
        sys.exit(3)

    tools, problems = scan(TOOLS)
    names = [t["name"] for t in tools if t["name"]]
    problems += [f"duplicate tool name: {n}" for n in sorted({n for n in names if names.count(n) > 1})]

    if len(tools) < args.min:
        problems.append(f"{len(tools)} tools, need at least {args.min}")
    if args.separate_staff and STAFF.exists():
        staff_tools, staff_problems = scan(STAFF)
        problems += staff_problems + [f"tool '{n}' is in both the student and staff registries" for n in sorted(set(names) & {t['name'] for t in staff_tools})]

    tiers = {t: sum(1 for x in tools if x["tier"] == t) for t in ("T0", "T1", "T2")}
    print(f"{len(tools)} tools (T0 {tiers['T0']}, T1 {tiers['T1']}, T2 {tiers['T2']})" + (f"; {problems[0]}" + (f" (+{len(problems) - 1} more)" if len(problems) > 1 else "") if problems else "; contract ok"))
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
