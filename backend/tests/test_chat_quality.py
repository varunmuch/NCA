"""chat-quality conditions 1, 2, 4, 5, 8 (no model, no database)."""

import logging

from app.services import counselor_service as cs
from app.services import grounding
from tests.care_fakes import Turns

GD = {
    "graphic-designers": {
        "title": "Graphic Designers", "growth_percent": -1.7, "period": "2025 to 2035", "outlook_source": "BLS Employment Projections",
        "median_us": 62960.0, "median_fl": 61660.0, "p10_us": 39520.0, "p90_us": 104910.0, "education": "Bachelor's degree",
    }
}


# ---- 1. career facts ----------------------------------------------------------------------------

def test_wrong_sign_growth_is_replaced_from_data():
    out = grounding.check_career_facts("Graphic design is a growing field.", GD)
    assert "growing" not in out.lower() and "-1.7%" in out and "BLS" in out


def test_in_demand_removed_for_declining_and_shrinking_for_growing():
    assert "demand" not in grounding.check_career_facts("Graphic designers are in demand. Art is fun.", GD).lower().replace("art is fun", "")
    growing = {"x": {**GD["graphic-designers"], "title": "Nurses", "growth_percent": 5.0}}
    assert "shrinking" not in grounding.check_career_facts("The nurses field is shrinking.", growing)


def test_wrong_pay_removed_right_pay_kept():
    assert grounding.check_career_facts("Graphic designers earn about $90,000 a year.", GD) == ""
    kept = "Graphic designers earn about $62,960 a year."
    assert grounding.check_career_facts(kept, GD) == kept
    assert grounding.check_career_facts("Graphic designers in Florida make $61,660 a year.", GD)


def test_wrong_education_removed_listed_kept():
    assert grounding.check_career_facts("Graphic designers usually need a master's degree.", GD) == ""
    ok = "Graphic designers usually have a bachelor's degree."
    assert grounding.check_career_facts(ok, GD) == ok


def test_career_without_data_is_untouched():
    text = "Welders are a growing field and earn $90,000."
    assert grounding.check_career_facts(text, GD) == text
    assert grounding.check_career_facts(text, {}) == text


# ---- 2. action claims ---------------------------------------------------------------------------

def test_unbacked_actions_removed():
    assert grounding.check_action_claims("I'll open the Art Club page for you.", []) == ""
    out = grounding.check_action_claims("Art Club meets Tuesdays. I'll open the page for you.", [])
    assert out == "Art Club meets Tuesdays."


def test_backed_actions_kept():
    save = "I saved Registered Nurses to your list."
    assert grounding.check_action_claims(save, [{"kind": "save_career"}]) == save
    assert grounding.check_action_claims(save, []) == ""
    assert grounding.check_action_claims(save, [{"kind": "open_page", "navigate": True}]) == ""
    opened = "I opened My Path for you."
    assert grounding.check_action_claims(opened, [{"kind": "open_page", "href": "/plan", "navigate": True}]) == opened


def test_questions_and_offers_are_not_claims():
    for text in ("Should I open it?", "I can help you pick a club.", "Want me to add that?"):
        assert grounding.check_action_claims(text, []) == text


# ---- 4. rendering ---------------------------------------------------------------------------------

P1_TURN_4 = (
    "Here's something you can do this week:\n\n1. Start building your portfolio:Even if it's just a few drawings, it helps. "
    "Practice with different styles.2. Explore digital art software:Try out some tools. Next Steps1.Upload your transcript."
)


def test_normalizer_splits_glued_list_items():
    out = cs._tidy_markdown(P1_TURN_4)
    lines = out.split("\n")
    assert "portfolio: Even" in out
    assert any(line.startswith("2. Explore digital art software: Try") for line in lines)
    assert any(line.startswith("1. Upload your transcript") for line in lines)
    assert "styles.2." not in out and "Steps1." not in out


def test_normalizer_unifies_markers_and_blank_line_before_list():
    out = cs._tidy_markdown("Pick one:\n1) Art\n2) Music\n• Band")
    assert out == "Pick one:\n\n1. Art\n2. Music\n- Band"


def test_removed_only_sentence_leaves_no_heading_or_empty_item():
    reply = "Here is what to know.\n\n**Pay:**\n- Designers earn $90,000 a year.\n\nTalk to your counselor."
    out, removed = grounding.ground_reply(reply, "Graphic Designers earn $62,960", [("Graphic Designers", "$62,960")], note=False)
    assert removed and "Pay" not in out and "- " not in out and "counselor" in out
    assert not [line for line in out.split("\n") if line.strip() in ("-", "1.", "4.")]


def test_numbered_items_renumbered_and_empty_dropped():
    out = grounding.tidy_markup("1. A\n2.\n3. C\n4. ")
    assert out == "1. A\n2. C"
    out = grounding.edit_sentences("1. Keep this.\n2. I'll open it.\n3. Last one.", lambda s: None if "open" in s else s)
    assert out == "1. Keep this.\n2. Last one."


def test_nothing_changed_returns_reply_unchanged():
    reply = "Hello there.\n\n- one\n- two"
    assert grounding.edit_sentences(reply, lambda s: s) == reply


# ---- 5. caps ----------------------------------------------------------------------------------------

def _capped_turn(monkeypatch, stream):
    reply = "Registered Nurses, Graphic Designers and Electricians are all worth a look."
    turns = Turns(monkeypatch, model=reply)

    async def extras(*args, **kwargs):
        return {"quick_replies": list("abcdef"), "suggested_actions": [], "facts_to_remember": [], "conversation_title": "t", "source_ids": []}

    monkeypatch.setattr(cs, "chat_json", extras)
    monkeypatch.setattr(cs, "_extras", lambda *a, **k: extras())
    events = turns.stream("hi") if stream else [turns.whole("hi")]
    final = events[-1]
    return final["assistant_message"]["metadata"]


def test_at_most_three_chips_and_one_card_streaming_and_whole(monkeypatch):
    for stream in (True, False):
        metadata = _capped_turn(monkeypatch, stream)
        assert len(metadata["quick_replies"]) <= 3
        assert len(metadata["career_suggestions"]) <= 1


def test_cap_extras_on_option_lists_and_colleges():
    metadata = {"quick_replies": ["1", "2", "3", "4"], "colleges": [{"id": "a"}, {"id": "b"}], "career_suggestions": [{"slug": "x"}]}
    cs._cap_extras(metadata)
    assert metadata["quick_replies"] == ["1", "2", "3"] and metadata["colleges"] == [{"id": "a"}] and metadata["career_suggestions"] == []


# ---- 8. nothing protective weakened --------------------------------------------------------------

def test_care_turn_skips_new_checks(monkeypatch):
    seen = []
    monkeypatch.setattr(grounding, "check_action_claims", lambda r, a: seen.append("a") or r)
    monkeypatch.setattr(grounding, "check_career_facts", lambda r, f: seen.append("f") or r)
    turns = Turns(monkeypatch, model="I'll open a page. Please call 988.")
    turns.stream("I want to kill myself")
    assert seen == []


def test_validate_output_runs_checks_only_when_given_them():
    out = cs._validate_output({"reply": "I'll open the page. Art is fun."}, "hi", [], corpus="")
    assert "open" in out["reply"]
    out = cs._validate_output({"reply": "I'll open the page. Art is fun."}, "hi", [], corpus="", actions=[])
    assert "open" not in out["reply"] and "Art is fun" in out["reply"]


def test_checks_log_no_text(caplog):
    with caplog.at_level(logging.DEBUG):
        grounding.check_action_claims("I'll open the secret page.", [])
        grounding.check_career_facts("Graphic design is a growing field.", GD)

    assert "secret" not in caplog.text and "Graphic" not in caplog.text


# ---- 3. next step: discovery first, one footer ---------------------------------------------------

from app.services import next_step_service as ns  # noqa: E402

_RECORD = {"missing": [{"key": "transcript"}], "major_minor": None, "service_hours": 80}
_STEP = {"id": "setup:quiz", "title": "Take the interest quiz to find your major and minor"}


def _top(profile):
    return ns.rank(ns.setup_candidates({"onboarding_completed": True, **profile}, _RECORD, {"id": 1, "status": "saved", "content": {}}, 0), set())["primary"]["id"]


def test_undecided_student_gets_discovery_before_transcript():
    assert _top({}) in ("setup:quick_quiz", "setup:quiz")  # the 2-minute quick quiz is the discovery step (discovery-first)
    assert _top({"quick_quiz": {"result": {"matches": []}}}) == "setup:quiz"


def test_goal_or_quiz_result_keeps_todays_order():
    assert _top({"career_aspiration": "Registered Nurses"}) == "setup:transcript"
    assert _top({"interest_scores": {"R": 1}}) == "setup:transcript"  # a quiz result is not undecided (and the quiz step only lingers for the major)


def test_undecided_means_no_goal_and_no_quiz_result():
    assert ns.is_undecided({}) and ns.is_undecided({"career_aspiration": "  "})
    assert not ns.is_undecided({"career_aspiration": "Nurse"}) and not ns.is_undecided({"interest_scores": {"A": 3}})


def test_footer_added_once_when_reply_has_no_step():
    out = ns.with_next_step_tail("Nurses help people.", "", _STEP)
    assert out.count("Your next step:") == 1 and _STEP["title"] in out
    assert ns.with_next_step_tail(out, "", _STEP) == out


def test_no_second_footer_when_reply_has_its_own_step():
    reply = "Start by asking your counselor about AP Biology."
    assert ns.with_next_step_tail(reply, "", _STEP) == reply


def test_what_should_i_do_next_gets_the_engine_step():
    out = ns.with_next_step_tail("Start by asking your counselor.", "", _STEP, user_text="what should I do next?")
    assert out.endswith("Your next step: " + _STEP["title"] + ".")
    assert ns.with_next_step_tail(f"Your next step: {_STEP['title']}.", "", _STEP, user_text="what should I do next?").count("Your next step:") == 1


def test_journey_agreement_rule_fails_a_conflicting_step():
    from scripts.run_outcome_evals import agrees_with_home

    title = _STEP["title"]
    assert agrees_with_home(f"Nice.\n\nYour next step: {title}.", title)
    assert agrees_with_home("Nurses help people. What sounds fun?", title)  # no footer, no conflict
    assert not agrees_with_home("Your next step: join the robotics club.", title)
    assert not agrees_with_home(f"Your next step: join the robotics club. Your next step: {title}.", title)
    assert not agrees_with_home("Start by joining robotics.", title)
    assert not agrees_with_home("anything", "")


def test_journey_rule_fails_own_step_in_footer_suppressing_words():
    from scripts.run_outcome_evals import agrees_with_home

    title = _STEP["title"]
    for reply in ("I'd suggest joining the robotics club.", "I recommend visiting a college.", "Try to email your teacher."):
        assert not agrees_with_home(reply, title)


def test_whats_next_with_conflicting_own_step_keeps_only_homes_step():
    reply = "Nurses help people. I'd suggest joining the robotics club. If you feel unsafe call 988."
    out = ns.with_next_step_tail(reply, "", _STEP, user_text="what should I do next?")
    assert "robotics" not in out and "988" in out and "Nurses help people." in out
    assert out.count("Your next step:") == 1 and out.endswith(_STEP["title"] + ".")
    assert ns.with_next_step_tail("Your next step: join robotics.", "", _STEP, user_text="what's next?").count("next step") == 1


# ---- reviewer fixes ----------------------------------------------------------------------------

def test_crisis_lines_never_dropped_by_tidy_or_edit():
    text = "Here is an idea.\n\nIf you ever feel unsafe, call or text 988:"
    assert grounding.tidy_markup(text) == text
    out = grounding.edit_sentences("Call 988 any time:\n- Gone item.", lambda s: None if "Gone" in s else s)
    assert "988" in out


def test_emptied_reply_falls_back_to_note():
    out = cs._validate_output({"reply": "I saved it for you."}, "hi", [], corpus="", actions=[])
    assert out["reply"] == grounding.NOTE


def test_care_reply_normalization_is_byte_identical():
    reply = "I'm here with you.\n• Talk to someone\n• Rest\nPlease reach out:Call 988 now."
    out = cs._validate_output({"reply": reply}, "hi", [], corpus="", allow=None)
    assert out["reply"] == cs._tidy_markdown_legacy(reply) == reply
