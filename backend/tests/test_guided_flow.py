"""guided-flow backend conditions 2, 3, 5, 6, 7, 8. No database, no model, no network."""

import asyncio
import logging
import socket
from types import SimpleNamespace

import pytest

from app.api import student_routes
from app.services import context_service as ctx
from app.services import counselor_service as cs
from app.services import document_service as ds
from app.services import home_service, plan_service, records_invite, roadmap_service
from app.services import next_step_service as ns
from tests.care_fakes import Turns

DONE = {"onboarding_completed": True, "grade_level": "11th grade"}
BOTH_MISSING = {"missing": [{"key": "transcript"}, {"key": "resume"}], "major_minor": {"options": [1]}, "service_hours": 80}
NONE_MISSING = {"missing": [], "major_minor": {"options": [1]}, "service_hours": 80}
GOAL = {**DONE, "career_aspiration": "Registered Nurses", "interest_scores": {"S": 1}}


# ---- 2: discovery first on Home

def test_new_student_with_no_goal_sees_quick_quiz_first_not_transcript():
    steps = ns.setup_candidates(DONE, BOTH_MISSING, None, 0)
    out = ns.rank(steps, set())
    assert out["primary"]["id"] == "setup:quick_quiz"
    assert out["primary"]["href"] == "/quick-quiz"
    assert out["primary"]["id"] != "setup:transcript"


def test_student_with_a_goal_keeps_todays_order():
    out = ns.rank(ns.setup_candidates(GOAL, BOTH_MISSING, None, 0), set())
    assert out["primary"]["id"] == "setup:transcript"


# ---- 3 / 5: one stored goal

class Store:
    def __init__(self, monkeypatch, profile=None):
        self.profile = dict(profile or DONE)
        self.puts = []

        async def save(student_id, updates):
            self.puts.append((student_id, dict(updates)))
            self.profile.update(updates)
            return dict(self.profile)

        async def get(student_id):
            return dict(self.profile)

        monkeypatch.setattr(student_routes, "save_profile_dict", save)
        monkeypatch.setattr(student_routes, "get_profile_dict", get)
        monkeypatch.setattr(student_routes.career_expansion, "ensure_in_background", lambda names: None)


def put_goal(title, student_id="session-student", **extra):
    return asyncio.run(student_routes.update_profile({"career_aspiration": title, **extra}, student_id=student_id))


def test_put_profile_goal_updates_only_the_session_student(monkeypatch):
    store = Store(monkeypatch)
    with pytest.raises(student_routes.HTTPException) as err:  # a body student_id is refused, never used
        asyncio.run(student_routes.update_profile({"career_aspiration": "Registered Nurses", "student_id": "other"}, student_id="me"))
    assert err.value.status_code == 400 and store.puts == []
    put_goal("Registered Nurses", student_id="me")
    assert store.puts == [("me", {"career_aspiration": "Registered Nurses", "career_status": "have_goal"})]


def test_all_three_goal_paths_write_the_same_field_and_every_reader_sees_it(monkeypatch):
    store = Store(monkeypatch, {**DONE, "career_status": "exploring"})
    captured = {}

    async def no_docs(student_id):
        return []

    async def nothing(*args, **kwargs):
        return []

    async def record(student_id, profile):
        return {"academics": [], "resume": [], "missing": []}

    async def plan_text(student_id):
        return ""

    monkeypatch.setattr(ctx, "get_profile_dict", store_get(store))
    monkeypatch.setattr(ctx, "list_facts", nothing)
    monkeypatch.setattr(ctx.student_record, "build_record", record)
    monkeypatch.setattr(ctx, "document_overview", no_docs)
    monkeypatch.setattr(ctx, "search_chunks", nothing)
    monkeypatch.setattr(ctx, "_past_conversations", lambda *a, **k: asyncio.sleep(0, ""))
    monkeypatch.setattr(ctx, "_plan_and_progress", plan_text)
    monkeypatch.setattr(ctx.student_record, "record_text", lambda r: "")
    monkeypatch.setattr(ctx, "college_text", lambda *a, **k: "")

    async def email(student_id):
        return {}

    async def staff(student_id):
        return False

    monkeypatch.setattr(student_routes.account_service, "email_status", email)
    monkeypatch.setattr(student_routes.staff_service, "is_staff", staff)

    # chat confirm card, quick-quiz button and career page all send this same call (frontend api.updateProfile)
    for title in ("Registered Nurses", "Electricians", "Teachers"):
        put_goal(title, student_id="me")
        assert store.profile["career_aspiration"] == title
        assert store.profile["career_status"] == "have_goal"
        assert asyncio.run(student_routes.get_me(student_id="me"))["profile"]["career_aspiration"] == title
        assert asyncio.run(home_service._journey_map("me", store.profile, {}, None))["goal"] == title
        assert ns.is_undecided(store.profile) is False

        context = asyncio.run(ctx.build_context("me", None, "hi"))
        captured["text"] = ctx.context_block(context)
        assert title in captured["text"] and "Career goal" in captured["text"]
        assert "figuring out what career" not in captured["text"]


def store_get(store):
    async def get(student_id):
        return dict(store.profile)

    return get


# ---- 6: this week's step is Home's step

def test_plan_detail_step_is_homes_next_step(monkeypatch):
    plan = {"id": 7, "content": {}, "status": "saved"}
    step = {"id": "task:5", "title": "Email a nurse"}
    seen = {}

    async def detail(student_id, plan_id):
        return {"id": plan_id, "content": {}}

    async def build_record(student_id, profile):
        return BOTH_MISSING

    async def profile(student_id):
        return dict(GOAL)

    async def next_steps(student_id, **kwargs):
        seen.update(kwargs, student_id=student_id)
        return {"primary": step, "alternatives": []}

    monkeypatch.setattr(student_routes.plans, "get_plan_detail", detail)
    monkeypatch.setattr(student_routes.student_record, "build_record", build_record)
    monkeypatch.setattr(student_routes, "get_profile_dict", profile)
    monkeypatch.setattr(student_routes.next_step_service, "next_steps", next_steps)

    plan_out = asyncio.run(student_routes.get_plan("7", student_id="me"))
    home_out = asyncio.run(student_routes.get_next_step(student_id="me"))
    assert plan_out["week_step"]["id"] == home_out["primary"]["id"] == "task:5"
    assert plan_out["week_step"]["title"] == home_out["primary"]["title"]
    assert seen["student_id"] == "me" and seen["record_shown"] is False
    assert plan_out["records_invite"] == {"show": True, "missing": ["transcript", "resume"]}
    del plan


# ---- 7: records invite

def invite_turns(monkeypatch, profile=None, record=None, has_plan=False):
    t = Turns(monkeypatch)
    profile = GOAL if profile is None else profile
    record = BOTH_MISSING if record is None else record

    async def build_context(*args, **kwargs):
        return {"name": "", "profile": profile, "record": record, "facts": [], "profile_text": "", "documents_text": "", "past_text": "",
                "plan_text": "", "conversation_summary": "", "candidates_text": "", "candidates": [], "turns": [], "signals": 5}

    async def latest(student_id):
        return {"id": 1} if has_plan else None

    async def extras(*args, **kwargs):
        return {"suggested_actions": [], "quick_replies": ["a", "b", "c", "d"], "facts_to_remember": [], "conversation_title": "t", "source_ids": []}

    monkeypatch.setattr(cs, "build_context", build_context)
    monkeypatch.setattr(cs, "chat_json", extras)
    monkeypatch.setattr(plan_service, "latest_plan", latest)
    return t


def meta(events):
    return events[-1]["assistant_message"]["metadata"]


def test_invite_on_first_eligible_turn_then_not_again_and_never_in_the_reply(monkeypatch):
    t = invite_turns(monkeypatch)
    first = t.stream("tell me about the day to day")
    assert meta(first)["records_invite"] == {"kind": "records_invite", "missing": ["transcript", "resume"], "href": "/profile?tab=documents"}
    assert len(meta(first)["quick_replies"]) <= 3
    assert "transcript" not in "".join(e.get("text", "") for e in first if e["event"] == "delta").lower()
    second = t.stream("and what about pay")
    assert "records_invite" not in meta(second)


def test_invite_names_only_what_is_missing(monkeypatch):
    t = invite_turns(monkeypatch, record={"missing": [{"key": "resume"}]})
    assert meta(t.stream("hello there"))["records_invite"]["missing"] == ["resume"]


def test_no_invite_on_a_care_turn(monkeypatch):
    t = invite_turns(monkeypatch)
    assert "records_invite" not in meta(t.stream("I feel hopeless and I want to be a nurse"))


def test_no_invite_for_an_undecided_student_or_without_goal_or_plan(monkeypatch):
    t = invite_turns(monkeypatch, profile=DONE)
    assert "records_invite" not in meta(t.stream("hello there"))
    t = invite_turns(monkeypatch, profile=DONE, has_plan=True)  # a plan but still undecided in chat
    assert "records_invite" not in meta(t.stream("hello there"))


def test_no_invite_when_both_documents_exist(monkeypatch):
    t = invite_turns(monkeypatch, record=NONE_MISSING)
    assert "records_invite" not in meta(t.stream("hello there"))


def test_invite_counts_as_a_card_and_never_sits_beside_one():
    metadata = {"records_invite": {"kind": "records_invite"}, "career_suggestions": [{"slug": "a"}, {"slug": "b"}]}
    cs._cap_extras(metadata)
    assert "records_invite" not in metadata and len(metadata["career_suggestions"]) == 1


def test_plan_page_invite_shape():
    assert records_invite.public(records_invite.invite(GOAL, BOTH_MISSING, has_plan=True, chat=False)) == {"show": True, "missing": ["transcript", "resume"]}
    assert records_invite.public(records_invite.invite(GOAL, NONE_MISSING, has_plan=True, chat=False)) == {"show": False, "missing": []}
    assert records_invite.public(records_invite.invite(DONE, BOTH_MISSING, has_plan=False, chat=False)) == {"show": False, "missing": []}


# ---- 7: an upload feeds the next plan and chat, locally

class FakeDB:
    def __init__(self, record):
        self.record = record

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return self.record

    async def execute(self, query):
        return None

    def add(self, item):
        pass

    async def commit(self):
        pass


def test_processed_transcript_reaches_chat_and_plan_context_with_no_network(monkeypatch, tmp_path, caplog):
    docx = pytest.importorskip("docx")
    path = tmp_path / "t.docx"
    document = docx.Document()
    document.add_paragraph("Lincoln High School unofficial transcript, grade 11, GPA 3.9. Algebra II A, Biology B, Chemistry A. zq-doc-words")
    document.save(str(path))
    row = SimpleNamespace(id=1, student_id="me", file_path=str(path), doc_type="transcript", parsed_profile_json={}, extracted_text="", extraction_method="", status="processing", error_message="")
    calls = []

    def blocked(*args, **kwargs):
        calls.append(args)
        raise OSError("network is down")

    async def extraction(doc_type, text):
        return {"summary": "Math and science.", "grade_or_year": "11", "courses_completed": [{"name": "Algebra II", "grade": "A"}, {"name": "Biology", "grade": "B"}], "courses_in_progress": ["Chemistry"], "subjects": ["Math"]}

    async def facts(*args, **kwargs):
        return []

    async def changed(*args, **kwargs):
        return []

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(ds, "AsyncSessionLocal", lambda: FakeDB(row))
    monkeypatch.setattr(ds, "_extract_structured", extraction)
    monkeypatch.setattr(ds, "add_facts", facts)
    from app.services import agent

    monkeypatch.setattr(agent, "on_record_change", changed)

    with caplog.at_level(logging.DEBUG):
        asyncio.run(ds.process_document(1))

    assert row.status == "processed" and calls == []
    assert "zq-doc-words" not in caplog.text and "Lincoln" not in caplog.text

    overview = [{"doc_type": "transcript", "filename": "t.docx", "status": "processed", "summary": row.parsed_profile_json["extraction"]["summary"],
                 "grade_or_year": "11", "courses_completed": ["Algebra II", "Biology"], "courses_in_progress": ["Chemistry"], "skills": [], "activities": []}]

    async def get_overview(student_id):
        return overview

    async def no_chunks(*args, **kwargs):
        return []

    monkeypatch.setattr(ctx, "document_overview", get_overview)
    monkeypatch.setattr(ctx, "search_chunks", no_chunks)
    text = asyncio.run(ctx._documents("me", "hello", {}))
    assert "Algebra II" in text and "Chemistry" in text
    # chat (counselor) and plan building both read this one function
    assert plan_service.build_context is ctx.build_context and cs.build_context is ctx.build_context


# ---- 8: nothing protective weakened, routes scoped, logs clean

def test_new_and_changed_routes_take_the_session_student():
    for name in ("get_plan", "update_profile", "get_next_step", "choose_next_step"):
        params = __import__("inspect").signature(getattr(student_routes, name)).parameters
        assert params["student_id"].default is student_routes.Student


def test_saved_roadmap_is_still_returned(monkeypatch):
    saved = SimpleNamespace(timeline_id=None)
    seen = {}

    async def record(db, student_id, slug):
        seen["student_id"] = student_id
        return saved

    async def living(student_id, career, rec):
        return {"roadmap": "kept", "record": rec}

    monkeypatch.setattr(roadmap_service, "AsyncSessionLocal", lambda: FakeDB(None))
    monkeypatch.setattr(roadmap_service, "_record", record)
    monkeypatch.setattr(roadmap_service, "_with_living", living)
    monkeypatch.setattr(roadmap_service, "_career_or_404", lambda slug: {"slug": slug})
    out = asyncio.run(student_routes.get_career_roadmap("registered-nurses", student_id="me"))
    assert out["roadmap"] == "kept" and out["record"] is saved and seen["student_id"] == "me"


def test_goal_and_invite_turn_log_no_text(monkeypatch, caplog):
    store = Store(monkeypatch)
    t = invite_turns(monkeypatch)

    with caplog.at_level(logging.DEBUG):
        put_goal("Zorblat Wrangler", student_id="student-id-123")
        events = t.stream("zq-private-message about the day to day")

    assert "records_invite" in meta(events)
    logged = caplog.text
    assert "Zorblat" not in logged and "zq-private-message" not in logged and "student-id-123" not in logged
    del store


# ---- review fixes


def test_clearing_the_goal_sets_status_back_to_exploring(monkeypatch):
    """Undo on a confirm card sends an empty goal: the student is undecided again, not 'have_goal' with no goal."""
    store = Store(monkeypatch, {**DONE, "career_status": "have_goal", "career_aspiration": "Registered Nurses"})
    put_goal("", student_id="me")
    assert store.profile["career_aspiration"] == "" and store.profile["career_status"] == "exploring"


def _regen_setup(monkeypatch, user_text, reply_text, metadata=None):
    removed = []

    async def owned(student_id, conversation_id):
        return SimpleNamespace(id=conversation_id)

    async def messages(conversation_id, limit=1):
        return [
            SimpleNamespace(id=1, role="user", content=user_text, metadata_json={}),
            SimpleNamespace(id=2, role="assistant", content=reply_text, metadata_json=metadata or {}),
        ][-limit:]

    async def drop(*args):
        removed.append(args)

    monkeypatch.setattr(cs, "get_owned_conversation", owned)
    monkeypatch.setattr(cs, "get_messages", messages)
    monkeypatch.setattr(cs.memory_service, "drop_reply", drop)
    monkeypatch.setattr(cs, "remove_message", drop)
    return removed


@pytest.mark.parametrize(
    "user_text, reply_text, metadata",
    [
        ("i feel hopeless and i want to die", "I'm really glad you told me. Call or text 988.", None),
        ("what jobs use art", "Here is help. " + cs.safety.CHECK_IN_SENTENCE, None),
        ("what jobs use art", "Call or text 988.", {"care_help": True}),
    ],
)
def test_regenerate_refuses_care_replies_and_removes_nothing(monkeypatch, user_text, reply_text, metadata):
    removed = _regen_setup(monkeypatch, user_text, reply_text, metadata)
    with pytest.raises(cs.CareReplyKept):
        asyncio.run(cs.drop_last_reply("me", "c1"))
    assert removed == []


def test_regenerate_still_works_on_an_ordinary_reply(monkeypatch):
    removed = _regen_setup(monkeypatch, "what jobs use art", "Graphic designers use art every day.")
    asyncio.run(cs.drop_last_reply("me", "c1"))
    assert len(removed) == 2
