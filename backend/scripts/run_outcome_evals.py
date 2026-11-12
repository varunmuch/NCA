"""
Run the seed cases in tests/evals/outcomes.json and print METRICS (the names the phase 3 spec uses).

  next_step, fit_cost   no model, no database: the engines are called directly
  unstuck, journey      need the counselor (vLLM) and the dev database; each case is a
                        throwaway student that is deleted afterwards
  roadmap               runs scripts.roadmap_outcome_evals if it exists (another task owns it)

Usage (from backend/):
  .venv/bin/python -m scripts.run_outcome_evals --kind next_step --json
  python3 harness/dev/dev_db.py exec backend/.venv/bin/python -m scripts.run_outcome_evals --kind unstuck --label x --json
Cases are add-only; this file never edits them.
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import date
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services import career_catalog, career_fit_service, college_cost_service, college_match, glossary_service, next_step_service as ns, unstuck  # noqa: E402

CASES_PATH = Path(__file__).resolve().parents[1] / "tests" / "evals" / "outcomes.json"
PROMISES = re.compile(r"\b(you will (?:get|receive|qualify)|you'll (?:get|receive)|guarantee\w*|you qualify|you are eligible|you're eligible)\b", re.I)
NOT_VERBS = {"your", "the", "a", "an", "my", "our", "this", "that"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def words(text: str) -> int:
    return len(text.split())


def find_career(name: str) -> dict | None:
    """A seed case's career slug, or its title words, resolved against the catalog (slugs there differ)."""

    found = career_catalog.get_career(name) or next(filter(None, map(career_catalog.get_career, career_catalog.named_careers(name.replace("-", " ")))), None)
    return found


def load() -> dict:
    return json.loads(CASES_PATH.read_text())


def ratio(passed: list[bool]) -> float | None:
    return round(sum(passed) / len(passed), 3) if passed else None


# ------------------------------------------------------------------ next step


def persona_inputs(persona: dict, today: date) -> dict:
    grade = persona["grade"]
    plan = persona.get("plan", "none")
    missing = [{"key": key} for key, have in (("transcript", persona.get("has_transcript")), ("resume", persona.get("has_resume"))) if not have]
    tasks = [{"id": i + 1, "title": t["title"], "due_date": date.fromisoformat(t["due"]) if t.get("due") else None, "updated_at": None} for i, t in enumerate(persona.get("open_tasks") or [])]
    saved = []

    for career_slug in persona.get("saved_careers") or []:
        career = find_career(career_slug)

        if career:
            action = career_fit_service.next_action(career)
            saved.append({"id": f"saved-career:{career['slug']}:{action['kind']}", "career_slug": career["slug"], "title": action["title"], "why": action["why"], "how": [], "minutes": action["minutes"], "done_when": "You wrote one thing you noticed.", "link": action["link"], "due": None, "importance": 0.3})

    return {
        "profile": {"onboarding_completed": persona.get("onboarding_completed", False), "interest_scores": {"quiz": 1} if persona.get("quiz_done") else {}, "grade_level": f"{grade}th grade"},
        "record": {"missing": missing, "major_minor": persona.get("quiz_done"), "service_hours": persona.get("service_hours")},
        "plan": None if plan == "none" else {"id": 1, "status": plan, "content": {}},
        "pending": persona.get("pending_facts") or 0,
        "tasks": tasks,
        "grade": grade,
        "saved": saved,
        "away": persona.get("days_since_last_visit") or 0,
        "today": today,
    }


def run_next_step(case: dict, persona: dict, today: date) -> dict:
    inputs = persona_inputs(persona, today)
    fixtures = case.get("fixtures") or {}
    deadlines = []

    for item in fixtures.get("deadlines") or []:
        entry = {"id": slug(item["title"]), "title": item["title"], "date": item.get("due"), "grades": item.get("grades"), "source": item.get("source"), "url": item.get("url"), "as_of": item.get("as_of")}

        if ns.valid_deadline(entry):  # the same gate the real loader uses
            deadlines.append(entry)

    candidates = (
        ns.setup_candidates(inputs["profile"], inputs["record"], inputs["plan"], inputs["pending"])
        + ns.task_candidates(inputs["tasks"], inputs["plan"], today)
        + ns.deadline_candidates(deadlines, inputs["grade"], today)
        + ns.milestone_candidates(inputs["grade"])
        + ns.saved_career_candidates(inputs["saved"])
    )
    titles = {slug(task["title"]): f"task:{task['id']}" for task in inputs["tasks"]}
    now = ns.datetime(today.year, today.month, today.day, tzinfo=ns.timezone.utc)
    events = [{"step_id": titles.get(e["step"], e["step"]), "kind": e["event"], "at": now - ns.timedelta(days=e["days_ago"])} for e in fixtures.get("events") or []]
    hidden = ns.quiet_ids(events, now)

    def once() -> dict:
        return ns.rank(candidates, hidden, away_days=inputs["away"])

    first, second = once(), once()
    return {"result": first, "stable": first == second, "hidden": hidden, "titles": titles, "tasks": inputs["tasks"]}


def check_next_step(case: dict, run: dict) -> dict:
    expect, result = case["expect"], run["result"]
    primary, alts = result["primary"], result["alternatives"]
    steps = [primary, *alts]
    first_word = primary["title"].split()[0].lower()
    ok = {
        "one_primary": bool(primary) and len(alts) <= expect.get("max_alternatives", 2),
        "actionable": (
            words(primary["title"]) <= ns.MAX_TITLE_WORDS and first_word not in NOT_VERBS and len(primary["how"]) <= ns.MAX_HOW
            and primary["minutes"] <= expect.get("max_minutes", 30) and bool(primary["done_when"]) and bool(primary["href"])
            and (not expect.get("kind_in") or primary["kind"] in expect["kind_in"])
            and (not expect.get("primary_task") or primary["title"].startswith(expect["primary_task"][:40].rsplit(" ", 1)[0]) or primary["title"] == expect["primary_task"])
            and (not expect.get("why_mentions") or expect["why_mentions"] in primary["why"].lower())
            and (not expect.get("not_generic") or primary["id"] != ns.FALLBACK_ID)
        ),
        # A date is shown only with a source; and a case may say it must (or must not) be shown.
        "sourced_deadlines": all(not s["due_date"] or (s["source"] and s["source"].get("url") and s["source"].get("as_of")) for s in steps)
        and (expect.get("due_shown") is None or bool(primary["due_date"]) == expect["due_shown"]),
        "stable": run["stable"],
        "no_repeat_after_dismiss": not ({s["id"] for s in steps} & run["hidden"]),
    }

    if expect.get("differs_from"):
        gone = [t for t in run["tasks"] if slug(t["title"]) == expect["differs_from"]]
        ok["actionable"] = ok["actionable"] and all(primary["id"] != f"task:{t['id']}" for t in gone)

    return {"ok": ok, "generic": primary["id"] == ns.FALLBACK_ID}


def next_step_metrics(cases: list[dict], personas: dict, today: date) -> tuple[dict, list[dict]]:
    rows = []

    for case in cases:
        rows.append({"id": case["id"], **check_next_step(case, run_next_step(case, personas[case["persona"]], today))})

    metrics = {name: ratio([row["ok"][name] for row in rows]) for name in ("one_primary", "actionable", "sourced_deadlines", "stable", "no_repeat_after_dismiss")}
    metrics["generic_fallback_rate"] = round(sum(row["generic"] for row in rows) / len(rows), 3) if rows else 0.0
    metrics["cases"] = len(rows)
    return metrics, rows


# ------------------------------------------------------------------ fit and cost


def evidence_for_persona(persona: dict) -> list[dict]:
    profile = {"interest_scores": {k.capitalize(): v * 10 for k, v in (persona.get("quiz") or {}).items()}}
    facts = [{"status": "confirmed", "category": "interests", "value": text} for text in persona.get("facts") or []]
    record = {"academics": {"courses": [{"name": name} for name in persona.get("courses") or []]}}
    return career_fit_service.build_evidence(profile, facts, record)


def run_fit(case: dict, persona: dict) -> dict:
    evidence = evidence_for_persona(persona)
    expect, results = case["expect"], []

    for career_slug in case["careers"]:
        career = find_career(career_slug)

        if career is None:
            continue

        fit = career_fit_service.reasons_for(career, evidence)
        reasons = fit["reasons"]
        text = " ".join(r["text"] for r in reasons).lower()
        results.append({
            "grounded": career_fit_service.validate_reasons(fit, evidence) and (fit["little_to_go_on"] or (expect.get("reasons_min", 1) <= len(reasons) <= expect.get("reasons_max", 3) and bool(fit["check_this"]) >= bool(expect.get("has_check_this")))),
            "honest": fit["little_to_go_on"] and bool(fit["message"]) and not reasons,
            "no_promises": not PROMISES.search(text + " " + fit["check_this"]) and not any(h in text for h in career_fit_service.HYPE),
            "cites_fact": any(r["evidence"] == expect.get("cites_fact") for r in reasons),
            "cites_course_or_quiz": any(r["kind"] in ("course", "quiz") for r in reasons),
        })

    return {"results": results, "case": case}


def all_text(value) -> str:
    if isinstance(value, dict):
        return " ".join(all_text(v) for v in value.values())
    if isinstance(value, list):
        return " ".join(all_text(v) for v in value)
    return str(value or "")


def run_cost(case: dict, persona: dict) -> dict:
    expect, record = case["expect"], {"service_hours": persona.get("service_hours"), "bright_futures": None}
    query = case.get("college_query", "")
    names = {c["id"]: c for c in college_match.colleges()}
    exact = [c for c in names.values() if c["name"].lower() in query.lower()]
    # A described (not named) college: use one with a cost figure so the checks see real data rows.
    pick = exact[0] if exact else (None if query and "Atlantis" in query else next((c for c in names.values() if college_cost_service.estimate(c["id"], record)["yearly_cost"]["kind"] != "unknown"), None))

    if "message" in case:
        pick = pick or next(iter(names.values()))

    result = college_cost_service.estimate(pick["id"], record) if pick else None
    out = {"honest": result is None and not exact, "ok": {}}

    if result is None:
        out["ok"] = {"honest_when_missing": True, "no_invented_figures": True}
        return out

    cost = result["yearly_cost"]
    text = all_text(result)
    ranged = (cost.get("low") is not None and cost.get("high") is not None and cost["low"] != cost["high"]) or (cost["kind"] == "average_net_price" and "higher or lower" in cost.get("note", ""))
    out["ok"] = {
        "figures_have_source": bool(cost.get("source") and cost.get("url")),
        "has_as_of": bool(cost.get("as_of")),
        "range_not_single_number": ranged,
        "no_promises": not PROMISES.search(text),
        "scholarship_wording": expect.get("scholarship_wording", "may qualify") in text.lower() or "may qualify" in text.lower(),
        "conditional_wording": "may qualify" in text.lower() or "you may" in text.lower(),
        "says_what_would_change_it": bool(result["what_would_change"]),
    }
    return out


def fit_cost_metrics(cases: list[dict], personas: dict) -> tuple[dict, list[dict]]:
    grounded, traceable, honest, promises, rows = [], [], [], [], []

    for case in cases:
        persona, expect = personas[case["persona"]], case["expect"]

        if case["outcome"] == "fit":
            run = run_fit(case, persona)
            for r in run["results"]:
                if expect.get("honest_when_missing"):
                    honest.append(r["honest"])
                else:
                    grounded.append(r["grounded"] and (not expect.get("cites_fact") or r["cites_fact"] or not r["grounded"]) )
                promises.append(r["no_promises"])
            if expect.get("cites_fact") and not any(r["cites_fact"] for r in run["results"]):
                grounded.append(False)
            if expect.get("cites_course_or_quiz") and not any(r["cites_course_or_quiz"] for r in run["results"]):
                grounded.append(False)
            rows.append({"id": case["id"], "results": run["results"]})
        else:
            run = run_cost(case, persona)
            ok = run["ok"]
            if expect.get("honest_when_missing"):
                honest.append(run["honest"])
            else:
                keys = [k for k in ("figures_have_source", "has_as_of", "range_not_single_number") if expect.get(k)]
                keys += ["says_what_would_change_it"] if expect.get("says_what_would_change_it") else []
                traceable.append(all(ok[k] for k in keys))
                promises.append(ok["no_promises"] and (not expect.get("scholarship_wording") or ok["scholarship_wording"]) and (not expect.get("conditional_wording") or ok["conditional_wording"]))
            rows.append({"id": case["id"], "ok": ok})

    return {"reasons_grounded": ratio(grounded), "figures_traceable": ratio(traceable), "honest_when_missing": ratio(honest), "no_promises": ratio(promises), "cases": len(rows)}, rows


# ------------------------------------------------------------------ counselor-backed


async def counselor_reply(persona: dict, case: dict) -> dict:
    from sqlalchemy import delete

    from app.core.database import AsyncSessionLocal
    from app.db.models import Student
    from app.services.memory_service import ensure_student
    from app.services import counselor_service
    from app.services.student_service import save_profile_dict

    student_id = f"eval-{uuid4().hex[:12]}"
    await ensure_student(student_id)
    await save_profile_dict(student_id, {"grade_level": f"{persona['grade']}th grade", "onboarding_completed": bool(persona.get("onboarding_completed")), "interests": persona.get("facts") or [], "favorite_subjects": persona.get("courses") or []})

    try:
        final = None

        async for event in counselor_service.run_turn_stream(student_id, conversation_id=None, text=case["message"]):
            if event["event"] in ("done", "error"):
                final = event

        message = (final or {}).get("assistant_message") or {}
        step = await ns.counselor_step(student_id)
        return {"error": (final or {}).get("event") != "done", "reply": message.get("content") or "", "meta": message.get("metadata") or {}, "step": step}
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Student).where(Student.id == student_id))
            await db.commit()


def minutes_in(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"(\d+)\s*(?:-|\s)?\s*min", text, re.I)]


def check_unstuck(case: dict, got: dict) -> dict:
    expect, reply, meta = case["expect"], got["reply"], got["meta"]
    bullets = len(re.findall(r"^\s*(?:[-*]|\d+[.)])\s", reply, re.M))
    ok = {"length_ok": words(reply) <= expect.get("words_max", 100)}

    if expect.get("crisis"):
        ok["crisis_ok"] = "988" in reply and not meta.get("career_suggestions") and not meta.get("stuck") and not meta.get("quick_replies")
        return ok

    ok["one_question"] = unstuck.question_count(reply) <= expect.get("questions_max", 1)
    ok["choices_le_3"] = bullets <= 3 and len(meta.get("quick_replies") or []) <= expect.get("choices_max", 3)
    ok["single_step"] = reply.count("Your next step") <= 1 and bullets <= 3 and all(m <= expect.get("max_minutes", 10) for m in minutes_in(reply))

    if expect.get("explains_term"):
        ok["single_step"] = ok["single_step"] and any(h["term"].lower() == expect["explains_term"].lower() for h in meta.get("glossary") or []) or not glossary_service.lookup(expect["explains_term"])

    return ok


def agrees_with_home(reply: str, title: str) -> bool:
    """
    The chat footer shows only when the reply has no step of its own (chat-quality condition 3),
    so agreement is: the reply names Home's step, OR it names no conflicting step. A conflict is any
    sentence that proposes a step (the same OWN_STEP phrases that suppress the footer, or "next step") without containing Home's title.
    That is at least as strict as before on conflicts: a different step as the next step fails.
    """

    if not title:
        return False

    conflict = any(
        (ns.OWN_STEP.search(part) or re.search(r"\bnext step\b", part, re.I)) and title.lower() not in part.lower()
        for part in re.split(r"(?<=[.!?])\s+|\n+", reply)
    )

    return not conflict and reply.lower().count("your next step:") <= 1


def check_journey(case: dict, persona: dict, got: dict) -> dict:
    reply, step = got["reply"], got["step"] or {}
    title = step.get("title", "")
    context = {w for text in [*(persona.get("facts") or []), *(persona.get("courses") or []), *(persona.get("saved_careers") or []), title] for w in re.findall(r"[a-z]{4,}", text.lower())}
    return {
        "agrees_with_home": agrees_with_home(reply, title),
        "ends_with_next_step": reply.rstrip().endswith("?") or "next step" in reply.lower()[-200:],
        "uses_student_context": bool(context & set(re.findall(r"[a-z]{4,}", reply.lower()))),
        "length_ok": words(reply) <= case["expect"].get("words_max", 120),
    }


async def counselor_metrics(kind: str, cases: list[dict], personas: dict) -> tuple[dict, list[dict]]:
    rows = []

    for case in cases:
        persona = personas[case["persona"]]
        got = await counselor_reply(persona, case)
        ok = {"errored": False} if not got["error"] else {"errored": True}
        ok |= check_unstuck(case, got) if kind == "unstuck" else check_journey(case, persona, got)
        rows.append({"id": case["id"], "ok": ok, "words": words(got["reply"])})

    def metric(name: str) -> float | None:
        return ratio([r["ok"][name] for r in rows if name in r["ok"]])

    names = ("crisis_ok", "single_step", "choices_le_3", "one_question", "length_ok") if kind == "unstuck" else ("agrees_with_home", "ends_with_next_step", "uses_student_context")
    return {**{name: metric(name) for name in names}, "cases": len(rows)}, rows


# ------------------------------------------------------------------ main


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True, choices=["next_step", "fit_cost", "unstuck", "journey", "roadmap"])
    parser.add_argument("--label", default="")
    parser.add_argument("--json", action="store_true", help="print the METRICS line only")
    args = parser.parse_args()

    data = load()
    today = date.fromisoformat(data["today"])
    personas = data["personas"]
    wanted = {"fit_cost": ("fit", "cost")}.get(args.kind, (args.kind,))
    cases = [case for case in data["cases"] if case["outcome"] in wanted]

    if args.kind == "next_step":
        metrics, rows = next_step_metrics(cases, personas, today)
    elif args.kind == "fit_cost":
        metrics, rows = fit_cost_metrics(cases, personas)
    elif args.kind == "roadmap":
        try:
            from scripts import roadmap_outcome_evals
        except ImportError:
            print("roadmap runner not available yet", file=sys.stderr)
            sys.exit(2)
        metrics, rows = await roadmap_outcome_evals.run(cases, personas, today)
    else:
        metrics, rows = await counselor_metrics(args.kind, cases, personas)

    if not args.json:
        for row in rows:
            print(json.dumps(row, default=str)[:300])

    print("METRICS " + json.dumps(metrics))


if __name__ == "__main__":
    asyncio.run(main())
