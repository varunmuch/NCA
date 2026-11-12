"""
Score the roadmap seed cases in tests/evals/outcomes.json against roadmap_service's living roadmap.
No model and no database: the roadmap is built from a fixed draft ladder, then the same pure
functions the app uses (build_path, merge_progress, whats_new, _clean, horizon_dates) are checked.

Metrics (names from the phase 3 spec): steps_actionable, dates_sourced, resources_from_list,
stale_flagged, progress_kept_on_refresh, you_are_here_correct. Each is the share of the cases
that test it; None when no case does. Case rd-08 (no career chosen: offer a compare step) has no
code path to score yet, so it is reported as not scored rather than passed.
"""

from datetime import date

from app.services import next_step_service, roadmap_service as rs

UNSOURCED_STEP = "Apply by 2026-12-01"  # a date no sourced deadline backs; it must never reach the student
BASE_LADDER = {
    "next_2_weeks": ("Get started this month.", ["Talk to your counselor about this career", "Write down two things you like about it"]),
    "this_semester": ("Learn what the work is like.", ["Watch one video about a day in this job"]),
    "this_school_year": ("Build a little experience.", ["Join one club or project that fits"]),
    "after_high_school": ("Choose where to learn next.", ["List three programs to look at"]),
}


def draft_ladder(extra_first: list[str] | None = None, with_unsourced: bool = True) -> dict:
    ladder = {}

    for key, (goal, steps) in BASE_LADDER.items():
        steps = list(steps)

        if key == "next_2_weeks":
            steps = (extra_first or []) + steps + ([UNSOURCED_STEP] if with_unsourced else [])

        ladder[key] = {"goal": goal, "steps": steps}

    return {"ladder": [{"horizon": rs.HORIZON_KEYS[key], **rung} for key, rung in ladder.items()]}


def done_marks(content: dict, texts: set[str] | None = None) -> dict:
    """done_steps in the shape set_step_done writes; texts=None marks every step done."""

    marks = {}

    for rung in content["ladder"]:
        for text in rung["steps"]:
            if (texts is None and text != UNSOURCED_STEP) or (texts and text in texts):
                marks[rs.step_key(text)] = {"text": text, "horizon": rung["horizon"], "at": "2026-10-01T00:00:00+00:00"}

    return marks


def shown_text(path: list[dict]) -> list[str]:
    return [step["title"] for horizon in path for step in horizon["steps"]]


def check_case(case: dict, persona: dict, today: date, deadlines: list[dict]) -> dict:
    expect, fixtures = case["expect"], case.get("fixtures") or {}
    ok: dict[str, bool] = {}
    checked = (fixtures.get("roadmap") or {}).get("checked_steps") or []
    content = draft_ladder(extra_first=checked)
    content["done_steps"] = done_marks(content) if case["persona"].endswith("_done") else done_marks(content, set(checked))
    sourced = {entry["date"] for entry in deadlines}
    dates = rs.horizon_dates(deadlines, persona.get("grade"), today)

    if "progress_kept" in expect:
        fresh = draft_ladder()  # a regenerated draft that no longer contains the checked steps
        merged = rs.merge_progress(content, fresh)
        path = rs.build_path(case.get("career", ""), merged, dates, sourced)
        done_titles = {step["title"] for horizon in path for step in horizon["steps"] if step["done"]}
        ok["progress_kept_on_refresh"] = bool(checked) and all(next_step_service._words(text) in done_titles for text in checked)

    path = rs.build_path(case.get("career", ""), content, dates, sourced)

    if "you_are_here_in" in expect:
        current = next((h["key"] for h in path if h["current"]), None)
        ok["you_are_here_correct"] = current in expect["you_are_here_in"]

    if "every_step_has" in expect:
        tracked = [step for horizon in path if horizon["key"] in rs.HORIZON_MINUTES for step in horizon["steps"]]
        fields = expect["every_step_has"]
        ok["steps_actionable"] = bool(tracked) and all(
            all(step.get(field) for field in fields) and step["minutes"] <= expect.get("max_minutes", 30) for step in tracked
        )

    if expect.get("dates_sourced") or expect.get("unsourced_date_removed"):
        shown = shown_text(path)
        listed = [d for horizon in path for d in horizon["dates"]]
        ok["dates_sourced"] = (
            not any(rs.DATE_IN_TEXT.search(text) and not all(found in sourced for found in rs.DATE_IN_TEXT.findall(text)) for text in shown)
            and all(d["date"] in sourced and d["source"] and d["url"] and d["as_of"] for d in listed)
        )

        if expect.get("unsourced_date_removed"):
            kept = rs.drop_unsourced_dates([fixtures["model_output"]["step"], "Talk to your counselor"], sourced)
            ok["dates_sourced"] &= kept == ["Talk to your counselor"]

    if expect.get("unknown_resource_dropped"):
        resources = rs.curated_resources("")
        real = resources[0]["id"]
        raw = {"picked_resources": [{"id": fixtures["model_output"]["resource"], "why": "x"}, {"id": real, "why": "y"}]}
        kept = {item["id"] for item in rs._clean(raw, resources)["picked_resources"]}
        ok["resources_from_list"] = kept == {real}

    if "shows_update_banner" in expect:
        generated = date.fromisoformat(fixtures["roadmap"]["generated_on"])
        changed = [c for c in fixtures.get("resources_changed") or [] if date.fromisoformat(c["changed_on"]) > generated]
        approved = [{"data_file": rs.RESOURCES_FILE, "change": "changed", "target_id": c["id"]} for c in changed]
        picked = {c["id"] for c in fixtures.get("resources_changed") or []}
        news = rs.whats_new(approved, picked, {})
        # a resource changed before the roadmap was made must not raise the banner
        stale_old = rs.whats_new([], picked, {})
        ok["stale_flagged"] = bool(news) and expect["lists_changed_resource"] in {n["id"] for n in news} and not stale_old

    return ok


async def run(cases: list[dict], personas: dict, today: date) -> tuple[dict, list[dict]]:
    deadlines = next_step_service.load_deadlines()
    rows, names = [], ("steps_actionable", "dates_sourced", "resources_from_list", "stale_flagged", "progress_kept_on_refresh", "you_are_here_correct")

    for case in cases:
        if "offers_compare_step" in case["expect"]:
            rows.append({"id": case["id"], "ok": {}, "note": "not scored: no code path yet"})
            continue

        rows.append({"id": case["id"], "ok": check_case(case, personas[case["persona"]], today, deadlines)})

    def metric(name: str) -> float | None:
        values = [row["ok"][name] for row in rows if name in row["ok"]]

        return round(sum(values) / len(values), 3) if values else None

    return {**{name: metric(name) for name in names}, "cases": len(cases)}, rows
