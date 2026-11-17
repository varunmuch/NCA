"""Slice 0: the student's NeoCity track and its four-year sheet. No database, no model. Uses a fixture `tracks` section."""

import asyncio
import copy
import json
import logging
import re
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.api import student_routes
from tests.care_fakes import Turns, deltas
from tests.test_memory_privacy_policy import share_db, staff_view  # noqa: F401
from app.services import counselor_service as cs
from app.services import next_step_service as ns
from app.services import sharing, staff_service
from app.services import pathways, plan_service, quick_quiz, school_courses, track_check, track_service, tracks

ROOT = Path(__file__).resolve().parents[2]
PROPOSAL = ROOT / "docs" / "proposals" / "data" / "2026-11-12-neocity-tracks.json"
FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "neocity_tracks_fixture.json").read_text(encoding="utf-8"))
TODAY = json.loads(school_courses.PATH.read_text(encoding="utf-8"))
BIO, ENG, CS = "biomedical", "engineering", "computer-science-ai"


def _run(coro):
    return asyncio.run(coro)


def _data(with_tracks=True):
    data = copy.deepcopy(TODAY)

    if with_tracks:
        data["courses"] += copy.deepcopy(FIXTURE["new_courses"])
        data["tracks"] = copy.deepcopy(FIXTURE["tracks"])

    return data


@pytest.fixture
def approved(monkeypatch):
    data = _data()
    monkeypatch.setattr(school_courses, "_data", lambda: data)
    school_courses._by_id.cache_clear()
    yield data
    school_courses._by_id.cache_clear()


@pytest.fixture
def profiles(monkeypatch, approved):
    state = {"me": {"grade_level": "10th grade"}, "other": {"track": ENG}}

    async def get(student_id):
        return dict(state[student_id])

    async def save(student_id, updates):
        state[student_id] = {**state[student_id], **updates}
        return state[student_id]

    monkeypatch.setattr(track_service, "get_profile_dict", get)
    monkeypatch.setattr(track_service, "save_profile_dict", save)
    track_service._undo.clear()
    return state


def scope(track, grade="10th grade"):
    return tracks.scope({"track": track, "grade_level": grade})


# ---- 1. data drafted, not applied ----------------------------------------------------

def _sheet():
    text = (ROOT / "docs" / "sources" / "neocity-pathways.md").read_text(encoding="utf-8")
    out = {}

    for heading, body in re.findall(r"^## (.+? Pathway)\n\n(.*?)(?=\n## |\Z)", text, re.S | re.M):
        rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in body.splitlines() if line.startswith("|")]
        out[heading.replace(" Pathway", "")] = [row[1:] for row in rows[2:]]

    return out


@pytest.mark.skipif(not PROPOSAL.exists() or not (ROOT / "docs" / "sources" / "neocity-pathways.md").exists(), reason="track draft and sheet transcription were removed by the person; nothing to compare")
def test_proposal_matches_the_sheet_cell_for_cell():
    proposal = json.loads(PROPOSAL.read_text(encoding="utf-8"))
    sheet = _sheet()
    section = proposal["tracks"]
    assert section["source"] == "NeoCity Pathways four-year plan" and section["as_of"] == "2026-11-12" and section["url"]
    assert {t["name"] for t in section["items"]} == {"Computer Science / AI", "Engineering", "Biomedical"}
    rows = list(tracks.ROW_LABELS)

    for track in section["items"]:
        assert set(track["years"]) == {"9", "10", "11", "12"}
        assert len(track["leads_to"]) >= 3

        for offset, grade in enumerate(("9", "10", "11", "12")):
            assert len(track["years"][grade]) == 6

            for index, row in enumerate(rows):
                assert track["years"][grade][row]["text"] == sheet[track["name"]][index][offset]

    assert {"math-spanish", "senior-science"} == {n["id"] for n in section["notes"]}
    assert "Math and Spanish courses may vary" in section["notes"][0]["text"]
    assert {c["name"] for c in proposal["new_courses"]} >= {"Intermediate Programming", "AP Cybersecurity", "AP Physics C: E&M", "Digital Media 1"}


def test_leads_to_slugs_exist_aliases_resolve_and_live_data_is_unchanged(approved):
    from app.services import career_catalog

    for track in FIXTURE["tracks"]["items"]:
        assert all(career_catalog.get_career(slug) for slug in track["leads_to"])

    assert tracks.resolve_id("Artificial Intelligence") == CS and tracks.resolve_id("Biodesign") == BIO and tracks.resolve_id("Engineering") == ENG
    assert school_courses.find("Human Body Systems") and school_courses.find("Artificial Intelligence in the World")
    assert subprocess.run(["git", "diff", "--quiet", "--", "backend/app/data/neocity_courses.json"], cwd=ROOT).returncode == 0


# ---- 2. set by the student only -------------------------------------------------------

def test_set_undo_reset_and_correction(profiles):
    first = _run(track_service.set_track("me", BIO))
    assert first["ok"] and first["data"] == {"track": BIO, "name": "Biomedical"} and first["summary"] == "You're in Biomedical."
    fix = _run(track_service.set_track("me", ENG))
    assert profiles["me"]["track"] == ENG
    assert _run(track_service.undo_track("me", fix["undo_token"]))["data"]["track"] == BIO
    assert profiles["me"]["track"] == BIO
    cleared = _run(track_service.set_track("me", None))
    assert profiles["me"]["track"] is None and cleared["undo_token"]
    _run(track_service.undo_track("me", cleared["undo_token"]))
    assert profiles["me"]["track"] == BIO


def test_undo_token_is_per_student_and_bad_values_refused(profiles):
    token = _run(track_service.set_track("me", BIO))["undo_token"]

    with pytest.raises(HTTPException) as err:
        _run(track_service.undo_track("other", token))

    assert err.value.status_code == 404 and profiles["other"]["track"] == ENG

    with pytest.raises(HTTPException) as err:
        _run(track_service.set_track("me", "robotics"))

    assert err.value.status_code == 400


def test_route_ignores_a_body_student_id_and_profile_put_refuses_track(profiles):
    body = student_routes.TrackChoice(**{"track": CS, "student_id": "other"})
    _run(student_routes.set_my_track(body, student_id="me"))
    assert profiles["me"]["track"] == CS and profiles["other"]["track"] == ENG

    with pytest.raises(HTTPException) as err:
        _run(student_routes.update_profile({"track": BIO}, student_id="me"))

    assert err.value.status_code == 400 and "track" not in student_routes.PROFILE_EDITABLE


def test_not_approved_refuses_set_and_shows_nothing(monkeypatch):
    data = _data(with_tracks=False)
    monkeypatch.setattr(school_courses, "_data", lambda: data)

    with pytest.raises(HTTPException) as err:
        _run(track_service.set_track("me", BIO))

    assert err.value.status_code == 409 and tracks.surface({"track": BIO}) == {"approved": False} and tracks.scope({"track": BIO}) is None


def test_model_text_never_sets_the_track(profiles):
    profiles["me"]["track"] = BIO
    reply = track_check.check_text("You should be in Engineering. Human Body Systems is great.", scope(BIO))
    assert profiles["me"]["track"] == BIO
    source = (ROOT / "backend" / "app").rglob("*.py")
    writers = [p.name for p in source if '"track":' in p.read_text(encoding="utf-8") and "save_profile_dict" in p.read_text(encoding="utf-8")]
    assert writers == ["track_service.py"]


def test_logs_never_hold_the_track_with_a_student(profiles, caplog):
    with caplog.at_level(logging.DEBUG):
        token = _run(track_service.set_track("me", BIO))["undo_token"]
        _run(track_service.undo_track("me", token))
        track_check.check_text("Take AP Biology.", scope(ENG))

    assert "me" not in caplog.text and "biomedical" not in caplog.text.lower()


# ---- 3. class steps come only from the sheet --------------------------------------------

OTHER_PATHWAY = {BIO: "Applied Engineering Technology 2", ENG: "Human Body Systems", CS: "Human Body Systems"}


@pytest.mark.parametrize("track", [BIO, ENG, CS])
def test_pathway_has_only_sheet_classes(approved, track):
    found = scope(track, "9th grade")
    on_sheet = {c["course"] for c in tracks.classes(found)}
    other = OTHER_PATHWAY[track]
    pathway = {"courses": [{"course": other, "grade": "10th grade", "why": ""}, {"course": "Digital Information Technology", "grade": "9th grade", "why": ""}, {"course": sorted(on_sheet)[0], "grade": "9th grade", "why": ""}, {"course": "Dual enrollment at Valencia College", "grade": "", "why": ""}]}
    out = tracks.apply_to_pathway(pathway, found)
    names = {c["course"] for c in out["courses"]}
    assert names <= on_sheet | {"Dual enrollment at Valencia College"} and other not in names and sorted(on_sheet)[0] in names
    assert all("citation" in c for c in out["courses"] if c["course"] in on_sheet)
    assert pathways.course_options("software-developers", found)[:len(on_sheet)] == tracks.course_names(found)
    text = tracks.catalog_text(found)
    assert other not in text and "Year 1" in text


def test_remaining_years_only(approved):
    names = tracks.course_names(scope(BIO, "11th grade"))
    assert "Medical Interventions" in names and "Human Body Systems" not in names and "Principles of Biomedical Science" not in names


def test_no_track_sees_three_labeled_sheets_and_no_pathway_classes(approved):
    found = scope(None)
    text = tracks.catalog_text(found)
    assert text.count("Track: ") == 3 and "Track: Biomedical" in text
    out = tracks.apply_to_pathway({"courses": [{"course": "AP Biology", "grade": "10th grade"}]}, found)
    assert out["courses"] == [] and len(out["sheets"]) == 3 and out["track"] is None
    assert tracks.surface({"grade_level": "10th grade"})["needs_track"] is True


def test_unapproved_output_equals_todays(monkeypatch):
    data = _data(with_tracks=False)
    monkeypatch.setattr(school_courses, "_data", lambda: data)
    assert tracks.catalog_text(None) == school_courses.catalog_text()
    plan = {"pathway": {"courses": [{"course": "AP Biology", "grade": "10th grade", "why": "x"}]}, "this_year": [], "next_steps": []}
    before = copy.deepcopy(plan)
    plan_service.apply_track(plan, {"track": BIO, "grade_level": "10th grade"})
    assert plan == before
    assert track_check.check_text("Take Human Body Systems.", None) == "Take Human Body Systems."
    assert pathways.course_options("x", None) == school_courses.for_career([])[:0] + pathways.course_options("x")


# ---- 4. the class-name check ---------------------------------------------------------------

def test_other_track_class_replaced_by_same_row_and_year(approved):
    out = track_check.check_text("Next year you will take Applied Engineering Technology 2. It builds skills.", scope(BIO))
    assert "Human Body Systems" in out and "Applied Engineering" not in out and out.endswith("It builds skills.")


def test_unlisted_catalog_class_and_alias_sentences_removed(approved):
    out = track_check.check_text("Digital Information Technology is fun. AP Biology fits you. Try English 10 Honors.", scope(BIO))
    assert out == "AP Biology fits you. Try English 10 Honors."
    assert track_check.check_text("AI in the World comes first.", scope(BIO)) in ("", "Human Body Systems comes first.") or "AI in the World" not in track_check.check_text("AI in the World comes first.", scope(BIO))


def test_sheet_only_reply_unchanged_and_outside_options_kept(approved):
    reply = "Human Body Systems and AP Biology are on your schedule. You could try Dual enrollment at Valencia College."
    assert track_check.check_text(reply, scope(BIO)) == reply


def test_math_and_spanish_kept_with_one_placement_line(approved):
    reply = "You might be ready for Calculus 1 Honors. Spanish 3 Honors is another option. Calculus 1 Honors helps."
    out = track_check.check_text(reply, scope(BIO))
    assert "Calculus 1 Honors" in out and "Spanish 3 Honors" in out
    assert out.count(school_courses.PLACEMENT_LINE) == 1
    assert track_check.check_text(out, scope(BIO)).count(school_courses.PLACEMENT_LINE) == 1


def test_off_sheet_science_and_english_still_replaced(approved):
    out = track_check.check_text("AP Physics C: E&M is great. Take AP European History? Try AP Seminar.", scope(BIO))
    assert "Physics C" not in out and "European" not in out
    assert track_check.check_text("AP Computer Science A is next.", scope(BIO)).startswith("AP Biology")
    assert school_courses.PLACEMENT_LINE not in out


def test_no_track_removes_only_names_on_no_sheet(approved):
    out = track_check.check_text("Take Human Body Systems. Take Digital Information Technology.", scope(None))
    assert out == "Take Human Body Systems."


def test_plan_sentences_checked_and_empty_items_dropped(approved):
    plan = {
        "this_year": [{"period": "Fall", "steps": [{"text": "Take Digital Information Technology."}]}, {"period": "Spring", "steps": [{"text": "Ask about AP Biology."}]}],
        "next_steps": [{"title": "Take Digital Information Technology", "how": ""}, {"title": "Visit a college", "how": "Go on a tour."}],
        "pathway": {"courses": [], "summary": "Applied Engineering Technology 2 helps. You'll grow."},
    }
    track_check.clean_plan(plan, scope(BIO))
    assert [p["period"] for p in plan["this_year"]] == ["Spring"] and len(plan["next_steps"]) == 1
    assert "Human Body Systems" in plan["pathway"]["summary"]


def test_citation_on_reply_sources(approved):
    assert track_check.names_sheet_class("Human Body Systems is yours.", scope(BIO))
    assert not track_check.names_sheet_class("Applied Engineering Technology 2.", scope(BIO))
    assert tracks.citation_text() == "NeoCity Pathways four-year plan, as of 2026-11-12"


# ---- 5. Year N of 4 and the notes ------------------------------------------------------------

def test_year_line_and_notes(approved):
    assert "Year 2 of 4: Human Body Systems" in tracks.context_text(scope(BIO, "10th grade"))
    senior = tracks.context_text(scope(BIO, "12th grade"))
    assert "Year 4 of 4" in senior and "Courses may vary. Counselors will place" in senior
    assert "Courses may vary. Counselors" not in tracks.context_text(scope(BIO, "10th grade"))
    assert "Math and Spanish courses may vary" in tracks.context_text(scope(BIO, "10th grade"))
    assert "Year " not in tracks.context_text(scope(BIO, "8th grade")).split("Source")[0].replace("Year 1", "") or tracks.year_line(scope(BIO, "8th grade")) is None
    assert tracks.year_line(scope(BIO, "")) is None
    surface = tracks.surface({"track": BIO, "grade_level": "10th grade"})
    assert surface["track_year"] == {"n": 2, "of": 4, "pathway_course": "Human Body Systems"} and {n["id"] for n in surface["sheet_notes"]} == {"math-spanish", "senior-science"}


# ---- 6. counselor exception ----------------------------------------------------------------

def test_counselor_allow_list(approved):
    for text in ("Ask your school counselor if you can take advanced math.", "Talk to your counselor about Spanish you took in middle school.", "Ask your school counselor about your senior year science class placement."):
        assert not school_courses.sends_to_counselor(text), text

    assert school_courses.sends_to_counselor("Ask your school counselor about AP Biology.")
    assert school_courses.sends_to_counselor("Talk to your counselor about English classes.")


def test_counselor_exception_off_until_approved(monkeypatch):
    data = _data(with_tracks=False)
    monkeypatch.setattr(school_courses, "_data", lambda: data)
    assert school_courses.sends_to_counselor("Ask your school counselor if you can take advanced math.")


def test_g10_step_never_sends_to_counselor_and_names_year_two(approved, monkeypatch):
    for found in (scope(BIO), scope(None), None):
        step = ns.milestone_candidates(10, found)[0]
        words = " ".join([step["title"], step["why"], *step["how"]])
        assert not school_courses.sends_to_counselor(words)

    assert "Human Body Systems" in ns.milestone_candidates(10, scope(BIO))[0]["why"]
    data = _data(with_tracks=False)
    monkeypatch.setattr(school_courses, "_data", lambda: data)
    step = ns.milestone_candidates(10, None)[0]
    assert not school_courses.sends_to_counselor(" ".join([step["title"], *step["how"]]))


# ---- 7. no switching, no ranking --------------------------------------------------------------

def test_switch_and_ranking_sentences_removed(approved):
    reply = "You could switch to Engineering. Biomedical would suit you better. Human Body Systems is on your schedule."
    assert track_check.check_text(reply, scope(BIO)) == "Human Body Systems is on your schedule."
    assert track_check.check_text("You could switch to Engineering. Take AP Biology.", scope(None)) == "Take AP Biology."


def test_new_copy_has_no_banned_phrases():
    banned = re.compile(r"switch(?:ing)? (?:to|tracks?)|wrong track|change (?:your )?track|leave (?:your )?track|better track", re.IGNORECASE)
    sources = [tracks.__file__, track_service.__file__, school_courses.__file__, ns.__file__]
    for path in sources:
        text = Path(path).read_text(encoding="utf-8")
        strings = re.findall(r'"([^"\n]{12,})"', text)
        assert not [s for s in strings if banned.search(s)], path


# ---- 8. quick quiz within the track ---------------------------------------------------------------

def _signals(profile=None):
    answers = {q["id"]: q["options"][0]["id"] for q in quick_quiz.QUESTIONS}
    clean, picked = quick_quiz.validate(answers, None)

    return quick_quiz.build_signals(clean, picked, profile or {}, [])


def test_tracked_quiz_matches_come_from_leads_to(approved):
    today = quick_quiz.build_result(_signals())
    for track in (BIO, ENG, CS):
        leads = set(tracks.get(track)["leads_to"])
        result = quick_quiz.build_result(_signals(), track=scope(track))
        assert {m["slug"] for m in result["matches"]} <= leads and result["matches"]
        assert len(result["matches"]) == 3 or result["fewer_matches"] is True
        assert all(m["reasons"] and not m.get("bridge") for m in result["matches"])
    assert quick_quiz.build_result(_signals(), track=scope(None))["matches"] == today["matches"]


def test_bridge_note_only_from_a_sourced_entry(approved):
    best = quick_quiz.build_result(_signals())["matches"][0]["slug"]
    track = next((t for t in (BIO, ENG, CS) if best not in tracks.get(t)["leads_to"]), None)
    assert track, "fixture answers should rank an out-of-track career first for some track"
    plain = quick_quiz.build_result(_signals(), track=scope(track))
    assert best not in {m["slug"] for m in plain["matches"]}
    entry = {"track": track, "slug": best, "note": "A bridge note.", "source": "S", "url": "https://x.example", "as_of": "2026-11-12"}
    approved["tracks"]["bridges"] = [entry, {**entry, "slug": "x", "source": ""}]
    shown = quick_quiz.build_result(_signals(), track=scope(track))
    match = next(m for m in shown["matches"] if m["slug"] == best)
    assert match["bridge"] == {"note": "A bridge note.", "source": "S", "url": "https://x.example", "as_of": "2026-11-12"}


# ---- 9. nothing weakened --------------------------------------------------------------------------------

def test_new_student_routes_take_the_session_student():
    import inspect

    for handler in (student_routes.set_my_track, student_routes.undo_my_track):
        parameters = inspect.signature(handler).parameters
        assert "student_id" in parameters and parameters["student_id"].default.dependency is student_routes.current_student_id
        assert not any("student" in name for name in student_routes.TrackChoice.model_fields)


def test_care_turn_is_not_checked(approved):
    from app.services import counselor_service

    reply = "I'm here with you. Applied Engineering Technology 2 is hard."
    out = counselor_service._validate_output({"reply": reply}, "hi", [], corpus=reply, allow=None, track_scope=None)
    assert out["reply"] == reply


# ---- follow-ups: staff visibility, care unchanged, thin quiz data, aliases ---------------------

def test_staff_detail_shows_track_only_when_sharing(approved, staff_view, monkeypatch):  # noqa: F811
    async def profile(sid):
        return {"grade_level": "10", "track": BIO}

    monkeypatch.setattr(staff_service, "get_profile_dict", profile)
    assert "track" not in staff_view()["profile"]
    asyncio.run(sharing.set_sharing("s1", True))
    assert staff_view()["profile"]["track"] == BIO
    asyncio.run(sharing.set_sharing("s1", False))
    assert "track" not in staff_view()["profile"]


def _care_run(monkeypatch, with_track):
    t = Turns(monkeypatch, model="I'm really glad you told me. Please call or text 988 right now.")
    seen = []
    found = scope(BIO) if with_track else None

    async def build_context(*args, track=True, **kwargs):
        use = found if track else None
        return {"name": "", "profile": {}, "facts": [], "profile_text": "p", "documents_text": "", "past_text": "", "plan_text": "",
                "conversation_summary": "", "candidates_text": "", "candidates": [], "turns": [], "signals": 5,
                "track_scope": use, "track_text": tracks.context_text(use)}

    async def stream(messages, **kwargs):
        seen.append(json.dumps(messages))
        yield "I'm really glad you told me. Please call or text 988 right now."

    monkeypatch.setattr(cs, "build_context", build_context)
    monkeypatch.setattr(cs, "chat_stream", stream)
    events = t.stream("I want to kill myself")

    return deltas(events), seen


def test_care_turn_is_byte_identical_with_and_without_a_track(approved, monkeypatch):
    plain = _care_run(monkeypatch, False)
    tracked = _care_run(monkeypatch, True)
    assert plain == tracked and plain[1]
    assert "NeoCity track" not in plain[1][0] and "Track:" not in tracked[1][0]


@pytest.mark.parametrize("quiz_based", [0, 1, 2])
def test_track_fills_matches_up_to_three_with_a_cited_reason(approved, monkeypatch, quiz_based):
    from app.services import career_catalog

    top = [m["slug"] for m in quick_quiz.build_result(_signals())["matches"]][:quiz_based]
    fillers = [c["slug"] for c in career_catalog.load_catalog()["careers"] if c["slug"] not in top and not c.get("variant_of")][:5 - quiz_based]
    next(t for t in approved["tracks"]["items"] if t["id"] == BIO)["leads_to"] = top + fillers
    real = quick_quiz._links
    monkeypatch.setattr(quick_quiz, "_links", lambda career, signal: real(career, signal) if career["slug"] in top else [])
    result = quick_quiz.build_result(_signals(), track=scope(BIO))
    assert len(result["matches"]) == 3 and "fewer_matches" not in result
    assert {m["slug"] for m in result["matches"]} <= set(top + fillers)
    assert [m["slug"] for m in result["matches"] if not m.get("from_track")] == [s for s in top if s in {m["slug"] for m in result["matches"]}]

    for match in result["matches"]:
        if match.get("from_track"):
            text = match["reasons"][0]["text"]
            assert "Biomedical track leads to" in text and "NeoCity Pathways four-year plan, as of 2026-11-12" in text


def test_fewer_matches_only_when_the_track_has_fewer_than_three(approved, monkeypatch):
    bio = next(t for t in approved["tracks"]["items"] if t["id"] == BIO)
    bio["leads_to"] = ["veterinarians", "no-such-career"]
    result = quick_quiz.build_result(_signals(), track=scope(BIO))
    assert result["fewer_matches"] is True and {m["slug"] for m in result["matches"]} <= {"veterinarians"}
    bio["leads_to"] = []
    assert quick_quiz.build_result(_signals(), track=scope(BIO))["matches"] == []


def test_stored_pathway_has_no_track_markers_but_reading_adds_them(approved):
    found = scope(BIO)
    stored = tracks.apply_to_pathway({"courses": [{"course": "AP Biology", "grade": "10th grade"}]}, found, mark_track=False)
    assert not {"track", "track_year", "sheet_notes", "sheets"} & set(stored)
    shown = tracks.apply_to_pathway(stored, found)
    assert shown["track"] == BIO and shown["track_year"]["n"] == 2 and shown["sheet_notes"]


def test_staff_detail_has_no_track_markers_anywhere_unless_sharing(approved, staff_view, monkeypatch):  # noqa: F811
    plan = {"id": "p", "content": {"pathway": {"courses": [], "track": BIO, "track_year": {"n": 2}, "sheet_notes": [{"id": "x"}], "sheets": [{"track": ENG}]}, "next_steps": []}}

    async def profile(sid):
        return {"grade_level": "10", "track": BIO}

    async def latest(sid):
        return copy.deepcopy(plan)

    monkeypatch.setattr(staff_service, "get_profile_dict", profile)
    monkeypatch.setattr(staff_service, "latest_plan", latest)
    off = json.dumps(staff_view())
    assert not any(f'"{key}"' in off for key in ("track", "track_year", "sheet_notes", "sheets"))
    asyncio.run(sharing.set_sharing("s1", True))
    assert '"track_year"' in json.dumps(staff_view())


def test_counselor_near_misses_are_still_replaced(approved):
    for text in ("Ask your counselor about honors English and math classes.", "ask your counselor which class to take senior year in chemistry", "Ask your school counselor about advanced math. Ask your counselor about AP Biology.", "Ask your school counselor if you can take advanced math and drop English."):
        assert school_courses.sends_to_counselor(text), text

    assert not school_courses.sends_to_counselor(school_courses.PLACEMENT_LINE)


def test_switch_filter_keeps_harmless_sentences(approved):
    keep = "An engineering degree would help you reach this career."
    assert track_check.check_text(keep, scope(BIO)) == keep
    keep2 = "Engineering classes build on your math. Many Biomedical students study biology in college."
    assert track_check.check_text(keep2, scope(BIO)) == keep2
    assert track_check.check_text("You might want to switch tracks. Take AP Biology.", scope(BIO)) == "Take AP Biology."
    assert track_check.check_text("Moving to the Engineering track could be a better fit. Take AP Biology.", scope(BIO)) == "Take AP Biology."


def test_find_resolves_the_sheet_aliases_once_approved(approved, monkeypatch):
    for alias, expect in (("English 10 Honors", "English 2 Honors"), ("AP Calculus AB", "AP Calculus AB & BC"), ("AP Government", "AP US Government and Politics"), ("AP Physics C: E&M", "AP Physics C: E&M")):
        assert school_courses.find(alias)["name"] == expect
    data = _data(with_tracks=False)
    monkeypatch.setattr(school_courses, "_data", lambda: data)
    assert school_courses.find("English 10 Honors") is None or school_courses.find("English 10 Honors")["name"] != "English 2 Honors"
