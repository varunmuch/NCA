"""chat-quality condition 6: direct scholarship answers, "I don't have that one", approved deadlines, cached names (no model)."""

from datetime import date

from app.services import counselor_service as cs
from app.services import grounding, info_needs, scholarship_answers as sa, scholarship_lookup
from tests.care_fakes import Turns, deltas

ENTRIES = [
    {"id": "fafsa-2027-28-open", "title": "File the 2027-28 FAFSA", "date": "2026-09-23", "rule": "Open now; file early", "grades": [12],
     "source": "U.S. Department of Education, Federal Student Aid", "url": "https://fsapartners.ed.gov/x", "as_of": "2026-11-12"},
    {"id": "sat-2027-03-06", "title": "Register for the March 6 SAT", "date": "2027-03-06", "rule": "Register by 2027-02-19", "grades": [11, 12],
     "source": "College Board", "url": "https://satsuite.collegeboard.org/x", "as_of": "2026-11-12"},
    {"id": "old", "title": "Old FAFSA thing", "date": "2026-01-01", "rule": "", "grades": [12], "source": "s", "url": "https://x.gov", "as_of": "2026-11-12"},
]
TODAY = date(2026, 11, 12)


def test_deadlines_in_context_with_source_grade_and_no_past_dates():
    text = sa.deadlines_text("When is the FAFSA deadline?", 12, TODAY, ENTRIES)
    assert "September 23, 2026" in text and "as of 2026-11-12" in text and "fsapartners.ed.gov" in text
    assert "has passed" in text and "SAT" not in text
    assert sa.deadlines_text("When is the FAFSA deadline?", 10, TODAY, ENTRIES) == ""
    assert "February 19, 2027" in sa.deadlines_text("when do I register for the SAT", 11, TODAY, ENTRIES)


def test_unapproved_date_removed_approved_kept():
    corpus = sa.deadlines_text("FAFSA deadline", 12, TODAY, ENTRIES)
    reply = "The FAFSA is due August 31.\nThe 2027-28 FAFSA opened September 23."
    out, removed = grounding.ground_reply(reply, corpus, note=False)
    assert "August 31" not in out and "September 23" in out and removed


def test_sentence_initial_cached_award_is_kept():
    corpus = "Florida Bright Futures Scholarship: Academic Scholars"
    reply = "The Florida Bright Futures Scholarship may help you pay for college."
    assert grounding.ground_reply(reply, corpus, note=False)[0] == reply
    # A made-up name stays out, even with "The" in front.
    out, removed = grounding.ground_reply("The Gold Palette Scholarship pays everything.", corpus, note=False)
    assert removed and "Gold Palette" not in out
    assert grounding.ground_reply("The Totally Fake Florida Bright Futures Scholarship is great.", corpus, note=False)[1]


def test_unknown_award_detected_known_ones_not():
    known = sa.known_names()
    assert sa.unknown_awards("Tell me about the Gold Palette Scholarship", known) == ["Gold Palette Scholarship"]
    assert sa.unknown_awards("tell me about the gold palette scholarship", known) == ["gold palette scholarship"]
    assert sa.unknown_awards("What about the Bright Futures Scholarship?", known) == []
    assert sa.unknown_awards("what scholarships can I get at UCF", known) == []
    assert sa.unknown_awards("Is the Pegasus Scholarships thing real", known) == []


def test_unknown_award_answer_is_code_built_and_name_stays_inside_it():
    reply = "The Gold Palette Scholarship gives $5,000 to artists. It is a great fit."
    out = sa.apply_unknown_awards(reply, "Tell me about the Gold Palette Scholarship", ["Gold Palette Scholarship"])
    assert out.startswith("I don't have that one") and "financial aid" in out and "studentaid.gov" in out
    assert out.count("Gold Palette") == 1 and "$5,000" not in out
    mixed = sa.apply_unknown_awards(
        "The Gold Palette Scholarship is great. Bright Futures needs 100 volunteer hours.",
        "Is the Gold Palette Scholarship real, and what about Bright Futures?", ["Gold Palette Scholarship"],
    )
    assert mixed.count("Gold Palette") == 1 and "volunteer hours" in mixed


def _turn(monkeypatch, text, model, request=None):
    turns = Turns(monkeypatch, model=model)
    monkeypatch.setattr(cs.info_needs, "needs_for", lambda *a, **k: request)

    async def asked(*args):
        return set()

    monkeypatch.setattr(cs, "_asked_before", asked)

    async def no_lookup(ids, **kwargs):
        return {"prompt": "", "corpus": "", "awards": [], "pages": []}

    monkeypatch.setattr(cs.scholarship_lookup, "for_turn", no_lookup)
    return turns, turns.stream(text)


def test_made_up_award_turn(monkeypatch):
    turns, events = _turn(monkeypatch, "Tell me about the Gold Palette Scholarship", "The Gold Palette Scholarship covers tuition for artists.")
    reply = turns.saved[-1].content
    assert reply.startswith("I don't have that one") and reply.count("Gold Palette") == 1


def test_no_transcript_preamble_before_a_scholarship_answer(monkeypatch):
    request = info_needs.needs_for("Tell me about Bright Futures", {}, set())
    assert request and request["question"].startswith("To check which scholarships fit you")
    turns, events = _turn(monkeypatch, "Tell me about Bright Futures", "Bright Futures may help you pay for college.", request)
    first = turns.saved[-1].content
    assert not first.startswith("To check which") and first.startswith("Bright Futures may help")
    assert "narrow this down" in first and first.index("narrow") > first.index("Bright Futures may")
    assert "narrow this down" in deltas(events)


# ---- chat-quality fix: sourced Bright Futures, opening dates, whole-sentence cuts, plain declines ----


def test_bright_futures_text_has_sourced_levels_and_hours_range():
    from app.services import scholarship_answers as sa

    text = sa.bright_futures_text()

    assert "3.50 weighted GPA" in text and "SAT 1330" in text and "as of" in text
    assert sa.hours_range() == "75 to 100"


def test_opening_date_is_labeled_opened_not_due():
    from app.services import scholarship_answers as sa

    entry = {"id": "fafsa-open", "title": "File the FAFSA", "date": "2026-09-23", "rule": "Open now", "source": "FSA", "url": "https://x.gov", "as_of": "2026-11-12"}
    line = sa.deadline_line(entry)

    assert "opened on September 23, 2026" in line and "not a due date" in line
    assert "this date has passed" not in line


def test_cited_facts_carry_text_the_reply_uses():
    from app.services import scholarship_answers as sa

    entry = {"id": "fafsa-open", "title": "File the FAFSA", "date": "2026-09-23", "rule": "Open now", "source": "FSA", "url": "https://x.gov", "as_of": "2026-11-12"}
    cited = sa.cited_facts("The FAFSA opened September 23, 2026. Florida Academic Scholars need 3.50.", [entry], True)

    assert any("September 23, 2026" in item["text"] for item in cited)
    assert any("3.50" in item["text"] for item in cited)


def test_us_abbreviation_does_not_split_a_bullet_into_a_fragment():
    from app.services import grounding

    reply = "- **AI Engineer** pays $140,300 in the U.S. and $999,999 in Florida."
    cut, _ = grounding.ground_reply(reply, "AI Engineer pays $140,300", [], note=False)

    assert "and $999,999 in Florida." not in cut
    assert not cut.strip().startswith("- and")


def test_no_detail_sentence_declines_and_points_to_official_page():
    from app.services import scholarship_answers as sa

    sentence = sa.no_detail_sentence()

    assert sentence.startswith("I don't have that exact detail") and "counselor" in sentence


def test_confirm_line_added_only_when_reply_lacks_a_pointer():
    from app.services import scholarship_answers as sa

    assert "official" in sa.confirm_line("FAMU has the Life-Gets-Better Scholarship.")
    assert sa.confirm_line("Check the official page for amounts.") == ""
    assert sa.confirm_line("I don't have a list of those.") == ""


def test_crisis_sentence_ending_in_us_does_not_shield_the_next_claim():
    """A 988 line ending in "U.S." is its own sentence, so a made-up figure after it is still removed."""
    from app.services import grounding

    reply = "If you are in crisis, call 988 anywhere in the U.S. Nurses earn $412,000 a year."
    cleaned, _ = grounding.ground_reply(reply, "Registered nurses median pay $86,070.", [], note=False)

    assert "988" in cleaned
    assert "412,000" not in cleaned


def test_confirm_line_never_says_we_have_no_data():
    """Shown after sourced figures, so it must not claim we have none."""
    from app.services import scholarship_answers

    line = scholarship_answers.confirm_line("Bright Futures Academic Scholars need a 3.5 GPA and 100 service hours.")

    assert line
    assert "don't have" not in line.lower()


def test_deadline_not_cited_for_a_shared_word():
    """A reply that only says "Florida" or "federal" does not cite every deadline with that word."""
    from app.services import scholarship_answers

    entry = {"id": "ffaa", "title": "Florida Financial Aid Application", "date": "2027-08-31", "url": "https://example.gov", "as_of": "2026-11-01", "source": "x"}

    assert scholarship_answers.cited_facts("Florida has many scholarships for federal aid.", [entry], False) == []
