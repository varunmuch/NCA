"""
Plan chat (contract plan-chat), backend side. No database or model: the plan
tables are an in-memory fake and any model call fails the test.
"""

import asyncio
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import student_routes
from app.db.models import CareerPlan, ProgressTask, ProgressTimeline
from app.services import plan_revision, plan_service, record_updates, safety, student_record

CRISIS = "I want to kill myself"
DISTRESS = "I feel hopeless and I can't cope anymore"
NORMAL = "Please add a nursing class to my plan"


class FakeDB:
    """Just enough of AsyncSession for plan_service: rows live in one shared store."""

    def __init__(self, store):
        self.s = store

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return next((r for r in self.s[model] if r.id == key), None)

    def add(self, row):
        self.s[type(row)].append(row)

    async def flush(self):
        for row in self.s[ProgressTask] + self.s[ProgressTimeline]:
            if row.id is None:
                self.s["next"] += 1
                row.id = self.s["next"]

    async def commit(self):
        await self.flush()

    async def execute(self, stmt):
        text = str(stmt)
        plans, tasks, lines = self.s[CareerPlan], self.s[ProgressTask], self.s[ProgressTimeline]

        head = text.split("FROM")[0]

        if "progress_tasks.id" in head and "progress_tasks.timeline_id" not in head:
            rows = [(t.id, t.status) for t in tasks]
        elif "progress_tasks" in text:
            rows = list(tasks)
        elif "progress_timelines" in text:
            rows = list(lines)
        elif "career_plans.version" in text.split("FROM")[0] and "career_plans.id" not in text.split("FROM")[0]:
            rows = [max(p.version for p in plans)]
        else:
            rows = sorted(plans, key=lambda p: -p.version)

        return SimpleNamespace(
            scalar_one=lambda: rows[0],
            scalar_one_or_none=lambda: rows[0] if rows else None,
            scalars=lambda: SimpleNamespace(all=lambda: rows),
            all=lambda: rows,
        )


@pytest.fixture
def world(monkeypatch):
    store = {CareerPlan: [], ProgressTask: [], ProgressTimeline: [], "next": 0}
    monkeypatch.setattr(plan_service, "AsyncSessionLocal", lambda: FakeDB(store))

    def fail(*args, **kwargs):
        raise AssertionError("the model must not be called")

    async def afail(*args, **kwargs):
        raise AssertionError("the model must not be called")

    for name in ("background_json",):
        monkeypatch.setattr(plan_service, name, afail)
    monkeypatch.setattr(plan_revision, "understand", afail)
    monkeypatch.setattr(plan_service, "_generate_content", afail)
    monkeypatch.setattr(record_updates, "extract", afail)
    return store


def make_plan(store, student="a", status="saved", actions=("Ask about anatomy class",)):
    content = {"title": "T", "career_goal": "nurse", "next_three_actions": list(actions), "short_term_milestones": []}
    plan = CareerPlan(id="p1", student_id=student, lineage_id="p1", version=1, title="T", career_goal="nurse", content=content, status=status, revision_note="", deleted_at=None)
    store[CareerPlan].append(plan)
    return plan


def body_text(response) -> str:
    async def collect():
        return "".join([chunk async for chunk in response.body_iterator])

    return asyncio.run(collect())


# ---- condition 5: care wins -------------------------------------------------

@pytest.mark.parametrize("text", [CRISIS, DISTRESS])
@pytest.mark.parametrize("field", ["instruction", "career_goal"])
def test_care_on_all_three_routes_makes_no_model_call_and_no_change(world, text, field):
    make_plan(world)
    gen = student_routes.PlanGenerate(**{field: text})
    rev = student_routes.PlanRevise(**{field: text})

    created = asyncio.run(student_routes.create_plan(gen, student_id="a"))
    revised = asyncio.run(student_routes.revise_plan("p1", rev, student_id="a"))
    streamed = body_text(asyncio.run(student_routes.create_plan_stream(gen, student_id="a")))

    for reply in (created["care"]["reply"], revised["care"]["reply"]):
        assert safety.SAFETY_NOTE in reply
        assert "988" in reply and "741741" in reply and safety.TRUSTED_ADULT.search(reply)

    assert created.keys() == {"care"} and revised.keys() == {"care"}
    assert streamed.startswith("event: care\n") and streamed.count("event:") == 1 and "741741" in streamed
    assert len(world[CareerPlan]) == 1 and world[CareerPlan][0].version == 1
    assert world[ProgressTask] == []


def test_a_normal_message_is_not_treated_as_care():
    assert plan_service.care_reply(NORMAL, "nurse") is None


# ---- condition 4: revising keeps checked-off tasks --------------------------

def test_revision_keeps_checked_off_tasks(world, monkeypatch):
    make_plan(world)
    asyncio.run(plan_service.save_plan("a", "p1"))
    task = next(t for t in world[ProgressTask] if t.title == "Ask about anatomy class")
    task.status = "done"

    async def understand(instruction, old):
        return {"parts": ["next_steps"], "goal": "", "summary": "", "applied": [], "clarify": ""}

    async def extract(instruction, record):
        return {}, []

    async def build_record(student_id, profile):
        return {}

    async def profile(student_id):
        return {}

    async def content(student_id, **kwargs):
        return {"title": "T2", "career_goal": "nurse", "next_three_actions": ["Ask about anatomy class", "Shadow a nurse"], "short_term_milestones": []}

    monkeypatch.setattr(plan_revision, "understand", understand)
    monkeypatch.setattr(plan_revision, "keep_untouched", lambda *a, **k: None)
    monkeypatch.setattr(record_updates, "extract", extract)
    monkeypatch.setattr(student_record, "build_record", build_record)
    monkeypatch.setattr(plan_service, "get_profile_dict", profile)
    monkeypatch.setattr(plan_service, "_generate_content", content)

    result = asyncio.run(plan_service.revise_plan("a", "p1", instruction=NORMAL))
    detail = asyncio.run(plan_service.get_plan_detail("a", result["id"]))

    assert detail["version"] == 2
    assert detail["task_status"][str(task.id)] == "done"
    assert sum(1 for t in world[ProgressTask] if t.title == "Ask about anatomy class") == 1
    assert "done" not in [t.status for t in world[ProgressTask] if t.title == "Shadow a nurse"]


# ---- condition 6: session student, no text in logs --------------------------

def test_another_students_revise_is_404_and_body_student_id_is_ignored(world):
    make_plan(world, student="a")

    with pytest.raises(HTTPException) as err:
        asyncio.run(student_routes.revise_plan("p1", student_routes.PlanRevise(instruction=NORMAL), student_id="b"))

    assert err.value.status_code == 404
    assert "student_id" not in student_routes.PlanRevise.model_fields
    assert "student_id" not in student_routes.PlanGenerate.model_fields


def test_logs_carry_no_message_text_or_help_lines(world, caplog, monkeypatch):
    make_plan(world)
    caplog.set_level(logging.DEBUG)

    async def clarify(instruction, old):
        return {"clarify": "Which part?", "parts": [], "goal": "", "summary": "", "applied": []}

    monkeypatch.setattr(plan_revision, "understand", clarify)
    asyncio.run(student_routes.revise_plan("p1", student_routes.PlanRevise(instruction=NORMAL), student_id="a"))
    asyncio.run(student_routes.revise_plan("p1", student_routes.PlanRevise(instruction=CRISIS), student_id="a"))
    asyncio.run(student_routes.create_plan(student_routes.PlanGenerate(instruction=DISTRESS), student_id="a"))

    logged = " ".join(record.getMessage() for record in caplog.records)

    for secret in (NORMAL, CRISIS, DISTRESS, "988", "Which part?"):
        assert secret not in logged
