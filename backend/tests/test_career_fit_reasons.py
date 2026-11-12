"""Fit reasons: each one points to something the student gave, no hype, honest when thin."""

from app.services import career_catalog
from app.services import career_fit_service as fit

PROFILE = {"favorite_subjects": ["biology"], "interest_scores": {"Investigative": 80, "Social": 20}}
FACTS = [{"status": "confirmed", "category": "hobbies", "value": "helping at the animal shelter"}]
RECORD = {"academics": {"courses": [{"name": "Anatomy"}], "in_progress": []}, "resume": {"skills": ["first aid"]}}


def _career():
    return next(c for c in career_catalog.load_catalog()["careers"] if "Biology" in c["subjects"] and "Investigative" in c["interests"])


def test_every_reason_has_source_and_real_evidence():
    evidence = fit.build_evidence(PROFILE, FACTS, RECORD)
    result = fit.reasons_for(_career(), evidence)
    assert 1 <= len(result["reasons"]) <= 3
    assert fit.validate_reasons(result, evidence)
    assert result["check_this"]

    for reason in result["reasons"]:
        assert reason["source"] and reason["evidence"]


def test_sources_say_where_it_came_from():
    evidence = fit.build_evidence(PROFILE, FACTS, RECORD)
    sources = {item["source"] for item in evidence}
    assert {"your quiz", "your hobbies", "your favorite subjects", "your Anatomy class", "your resume"} <= sources


def test_invented_reason_fails_validation():
    evidence = fit.build_evidence(PROFILE, FACTS, RECORD)
    result = {"reasons": [{"text": "You like math.", "source": "your interests", "evidence": "math"}]}
    assert not fit.validate_reasons(result, evidence)


def test_no_hype_words():
    evidence = fit.build_evidence(PROFILE, FACTS, RECORD)
    result = fit.reasons_for(_career(), evidence)
    text = " ".join(r["text"] for r in result["reasons"]).lower() + result["check_this"].lower()
    assert not any(word in text for word in fit.HYPE)


def test_little_to_go_on_suggests_quiz():
    result = fit.reasons_for(_career(), [])
    assert result["little_to_go_on"] and result["reasons"] == [] and result["suggest"] == "quiz"
    assert "quiz" in result["message"].lower()


def test_next_action_is_one_concrete_thing():
    for career in career_catalog.load_catalog()["careers"][:40]:
        action = fit.next_action(career)
        assert action["kind"] in {"video", "class", "person"}
        assert action["minutes"] <= 30 and len(action["title"].split()) <= 12
        assert action["title"].split()[0] in {"Watch", "Look", "Ask"}
        assert action["why"]


def test_saved_careers_become_candidates(monkeypatch):
    import asyncio

    class Result:
        def scalars(self):
            return self

        def all(self):
            return [_career()["slug"]]

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, query):
            assert "student_id" in str(query)
            return Result()

    monkeypatch.setattr("app.core.database.AsyncSessionLocal", lambda: Session())
    out = asyncio.run(fit.candidates_from_saved_careers("s1"))
    assert len(out) == 1 and out[0]["due"] is None and out[0]["minutes"] <= 30


def test_sources_read_as_noun_phrases_and_give_two_or_three_reasons():
    evidence = fit.build_evidence(PROFILE, FACTS, RECORD)
    result = fit.reasons_for(_career(), evidence)
    assert 2 <= len(result["reasons"]) <= 3

    for reason in result["reasons"]:
        assert reason["source"].startswith("your ")
        assert not reason["source"].startswith("from ")
