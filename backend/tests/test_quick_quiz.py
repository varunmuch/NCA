"""Quick quiz: tap-only, 3 catalog matches with multi-signal reasons, seeds the full quiz, ranks before the transcript."""

import asyncio

import pytest
from fastapi import HTTPException

from app.services import career_catalog, interest_quiz, quick_quiz
from app.services import next_step_service as ns
from app.services import student_service


def _run(coro):
    return asyncio.run(coro)


def _answers(pick):
    return {q["id"]: pick(q) for q in quick_quiz.QUESTIONS}


def _lean(*types):
    """Choose, per question, the option whose types overlap the wanted ones (else the first)."""

    def pick(question):
        for option in question["options"]:
            if set(option["types"]) & set(types):
                return option["id"]
        return "a"

    return _answers(pick)


@pytest.fixture
def store(monkeypatch):
    state = {"profile": {}, "facts": [], "saved": None}

    async def get_profile(student_id):
        return dict(state["profile"])

    async def facts(student_id):
        return state["facts"]

    async def save(student_id, updates):
        state["saved"] = updates
        state["profile"] = {**state["profile"], **updates}
        return state["profile"]

    monkeypatch.setattr(student_service, "get_profile_dict", get_profile)
    monkeypatch.setattr(student_service, "list_facts", facts)
    monkeypatch.setattr(student_service, "save_profile_dict", save)
    return state


# ---- 1. tap-only and short ----------------------------------------------------------

def test_between_8_and_12_questions_each_with_two_options():
    public = quick_quiz.public_questions()
    assert 8 <= len(public) <= 12
    assert all(len(q["options"]) == 2 for q in public)
    assert all(set(o) == {"id", "label"} for q in public for o in q["options"])  # the mapping stays in code


def test_every_option_maps_to_a_type_or_subject():
    subjects = set(career_catalog.all_subjects())

    for question in quick_quiz.QUESTIONS:
        for option in question["options"]:
            assert option["types"] or option["subjects"]
            assert set(option["types"]) <= set(career_catalog.INTEREST_LABELS)
            assert set(option["subjects"]) <= subjects


def test_unknown_question_or_option_is_400(store):
    for bad in ({"nope": "a"}, {"q1": "z"}):
        with pytest.raises(HTTPException) as caught:
            _run(quick_quiz.submit("s1", bad))
        assert caught.value.status_code == 400


# ---- 2. three matches, multi-signal reasons -------------------------------------------

def _check_result(result, kinds_needed=2):
    slugs = [m["slug"] for m in result["matches"]]
    assert len(slugs) == 3 and len(set(slugs)) == 3
    assert all(career_catalog.get_career(slug) for slug in slugs)  # catalog only
    texts = [m["reasons"][0]["text"] for m in result["matches"]]
    assert len(set(texts)) == 3
    assert result["note"] and "not a test result" in result["note"]
    assert [link["href"] for link in result["links"]] == [f"/explore/{s}" for s in slugs]
    leads = {m["reasons"][0]["signals"][0]["label"] for m in result["matches"]}
    assert len(leads) > 1  # no single signal leads all three

    for match in result["matches"]:
        signals = match["reasons"][0]["signals"]
        assert len(signals) >= 2
        assert len({s["kind"] for s in signals}) >= kinds_needed


def test_only_quiz_answers_cites_two_different_answers(store):
    result = _run(quick_quiz.submit("s1", _lean("Investigative", "Social")))
    _check_result(result, kinds_needed=1)

    for match in result["matches"]:
        signals = match["reasons"][0]["signals"]
        assert len({s["label"] for s in signals}) >= 2 and {s["kind"] for s in signals} == {"quick_quiz"}


def test_profile_plus_quiz_gives_two_kinds_and_cited_signals_really_map(store):
    store["profile"] = {"interests": ["drawing"], "favorite_subjects": ["biology"]}
    result = _run(quick_quiz.submit("s1", _lean("Investigative", "Social")))
    _check_result(result, kinds_needed=2)

    for match in result["matches"]:
        career = career_catalog.get_career(match["slug"])
        text = match["reasons"][0]["text"]

        if "drawing" in text:  # only a career that really maps to drawing may cite it
            assert "Artistic" in career["interests"][:3] or "Art & Design" in career["subjects"]


def test_confirmed_facts_count_and_suggested_do_not(store):
    store["facts"] = [
        {"status": "confirmed", "category": "hobbies", "value": "building robots"},
        {"status": "suggested", "category": "hobbies", "value": "painting murals"},
    ]
    result = _run(quick_quiz.submit("s1", _lean("Investigative")))
    cited = [s for m in result["matches"] for s in m["reasons"][0]["signals"]]
    assert not any("murals" in s["label"] for s in cited)
    assert all(s["kind"] in {"quick_quiz", "profile", "fact"} for s in cited)


def test_pick_for_me_answers_are_not_cited_as_chosen(store):
    answers = _lean("Investigative", "Social")
    first = next(iter(answers))
    result = _run(quick_quiz.submit("s1", answers, [first]))
    label = quick_quiz._option(first, answers[first])["label"]
    assert label not in {s["label"] for m in result["matches"] for s in m["reasons"][0]["signals"]}


def test_nothing_to_go_on_is_a_friendly_400(store):
    with pytest.raises(HTTPException) as caught:
        _run(quick_quiz.submit("s1", {}))
    assert caught.value.status_code == 400


# ---- 3. seeds the full quiz; never writes interest_scores ------------------------------

def test_saved_with_the_student_and_interest_scores_untouched(store):
    _run(quick_quiz.submit("s1", _lean("Artistic")))
    assert set(store["saved"]) == {"quick_quiz"}
    assert "interest_scores" not in store["profile"]
    assert _run(quick_quiz.load("s1"))["result"]["matches"]


def test_seed_prefills_activities_for_leaned_types_and_subjects(store):
    _run(quick_quiz.submit("s1", _lean("Artistic")))
    seed = quick_quiz.seed(store["profile"])
    artistic = {qid for qid, kind, _ in interest_quiz.ACTIVITIES if kind == "Artistic"}
    assert artistic <= set(seed["activities"]) and all(1 <= v <= 5 for v in seed["activities"].values())
    assert len(seed["subjects"]) <= interest_quiz.MAX_SUBJECTS and "Art & Design" in seed["subjects"]
    assert quick_quiz.seed({}) is None


# ---- 3. ranking ------------------------------------------------------------------------

_RECORD = {"missing": [{"key": "transcript"}], "major_minor": None, "service_hours": 80}


def _top(profile):
    steps = ns.setup_candidates({"onboarding_completed": True, **profile}, _RECORD, {"id": 1, "status": "saved", "content": {}}, 0)
    return ns.rank(steps, set())["primary"]["id"]


def test_undecided_without_quick_result_gets_quick_quiz_first():
    assert _top({}) == "setup:quick_quiz"


def test_after_quick_quiz_full_quiz_still_beats_transcript():
    assert _top({"quick_quiz": {"result": {"matches": [1]}}}) == "setup:quiz"


def test_goal_set_student_order_unchanged():
    assert _top({"career_aspiration": "Registered Nurses"}) == "setup:transcript"
    assert _top({"interest_scores": {"Artistic": 80}}) == "setup:transcript"
