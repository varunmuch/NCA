"""Discovery-first privacy (quick-quiz part): no quiz answer, goal or name in logs; student routes take the session student; staff see none of it."""

import asyncio
import inspect
import logging
from pathlib import Path

from app.api import student_routes
from app.services import quick_quiz, student_service


def test_quick_quiz_logs_no_answers_names_or_ids(monkeypatch, caplog):
    state = {"profile": {"interests": ["drawing"], "preferred_name": "Zorblat"}}

    async def get_profile(student_id):
        return dict(state["profile"])

    async def facts(student_id):
        return []

    async def save(student_id, updates):
        state["profile"].update(updates)
        return state["profile"]

    monkeypatch.setattr(student_service, "get_profile_dict", get_profile)
    monkeypatch.setattr(student_service, "list_facts", facts)
    monkeypatch.setattr(student_service, "save_profile_dict", save)

    answers = {q["id"]: q["options"][0]["id"] for q in quick_quiz.QUESTIONS}

    with caplog.at_level(logging.DEBUG):
        asyncio.run(quick_quiz.submit("student-id-123", answers))
        asyncio.run(quick_quiz.load("student-id-123"))

    logged = " ".join(record.getMessage() for record in caplog.records).lower()
    labels = [o["label"].lower() for q in quick_quiz.QUESTIONS for o in q["options"]]
    assert not any(label in logged for label in labels)
    assert "drawing" not in logged and "zorblat" not in logged and "student-id-123" not in logged


def test_quick_quiz_routes_take_the_session_student_only():
    for handler in (student_routes.get_quick_quiz, student_routes.submit_quick_quiz):
        params = inspect.signature(handler).parameters
        assert "student_id" in params and params["student_id"].default is student_routes.Student

    assert "student_id" not in student_routes.QuickQuizAnswers.model_fields  # a body student id is not even read


def test_staff_code_never_reads_quick_quiz_answers():
    root = Path(student_routes.__file__).resolve().parents[1]

    for name in ("api/staff_routes.py", "services/staff_service.py"):
        assert "quick_quiz" not in (root / name).read_text()
