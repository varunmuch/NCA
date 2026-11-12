"""chat-quality 7e: `create` without --seed makes an empty profile (stubbed: no database)."""

import asyncio

from scripts import ui_test_account as acct


def _run(monkeypatch, seed):
    saved = []

    async def signup(email, password, name):
        return {"student_id": "stu-1"}

    async def save(student_id, data):
        saved.append(data)

    monkeypatch.setattr(acct, "signup_with_password", signup)
    monkeypatch.setattr(acct, "save_profile_dict", save)

    if seed:
        return None, saved

    return asyncio.run(acct.create(False)), saved


def test_create_without_seed_saves_no_profile(monkeypatch):
    out, saved = _run(monkeypatch, False)
    assert saved == [] and out["student_id"] == "stu-1"
    assert "onboarding_completed" not in str(saved)


def test_seed_profile_unchanged():
    assert acct.PROFILE["favorite_subjects"] == ["Art", "Biology"] and acct.PROFILE["onboarding_completed"] is True
