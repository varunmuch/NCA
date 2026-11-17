"""
Every test sees only the committed catalog: the careers students have added
on this server (storage/catalog/) are swapped for an empty store.
"""

import asyncio
import os

import pytest

# Tests never touch the memory store unless they opt in; they use the hash embedder.
os.environ.setdefault("CIE_MEMORY", "0")
os.environ.setdefault("CIE_EMBEDDER", "hash")

from app.services import career_catalog, career_web_fallback, field_quiz, next_step_service


@pytest.fixture(autouse=True)
def empty_added_store(tmp_path, monkeypatch):
    monkeypatch.setattr(career_catalog, "ADDED_PATH", tmp_path / "added_careers.json")
    monkeypatch.setattr(field_quiz, "ADDED_ITEMS_PATH", tmp_path / "field_quiz_items.json")
    monkeypatch.setattr(career_web_fallback, "DRAFTS_PATH", tmp_path / "draft_careers.json")
    # Each test runs its own event loop, so it gets its own lock.
    monkeypatch.setattr(career_web_fallback, "_lock", asyncio.Lock())
    career_catalog.reload_catalog()
    yield
    career_catalog.reload_catalog()


@pytest.fixture(autouse=True)
def no_counselor_next_step(monkeypatch):
    """Counselor tests don't read the database for the next step unless they set it."""

    async def none(student_id):
        return None

    monkeypatch.setattr(next_step_service, "counselor_step", none)


@pytest.fixture(scope="session")
def scans(tmp_path_factory):
    """Synthetic scans with known contents (fake students; see make_scan_fixtures)."""

    from tests.scan_support import scan_dir

    return scan_dir(tmp_path_factory.mktemp("scan_fixtures"))
