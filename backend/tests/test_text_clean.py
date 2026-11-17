from app.services.text_clean import clean_items, clean_paragraph, clean_strings, plain_text


def test_bold_markers_are_removed():
    assert plain_text("Learn **Python** and ****SQL*****.") == "Learn Python and SQL."
    assert plain_text("Try __statistics__ first") == "Try statistics first"


def test_made_up_field_names_are_dropped():
    junk = "future_steps_10th_12th_grade_2_years_out_of_high_school_4_years_out_of_high"
    assert clean_items(["Join a coding club.", junk]) == ["Join a coding club."]


def test_junk_appended_after_prose_is_cut():
    text = "Ask yourself if you like puzzles. next_steps_10th_12th_grade_2_years"
    assert clean_paragraph(text) == "Ask yourself if you like puzzles."


def test_sentence_split_across_items_is_rejoined():
    items = [
        "Take a free course on Python or R, which are super-",
        "important for Data Scientists.",
        "Join a coding club at school.",
    ]
    assert clean_items(items) == [
        "Take a free course on Python or R, which are super-important for Data Scientists.",
        "Join a coding club at school.",
    ]


def test_trailing_fragment_is_trimmed():
    assert clean_paragraph("You like math. You also enjoy building and") == "You like math."


def test_repeats_and_limit():
    items = ["Shadow a data analyst.", "Shadow a data analyst!", "Volunteer to chart survey results."]
    assert clean_items(items, max_items=5) == ["Shadow a data analyst.", "Volunteer to chart survey results."]


def test_nested_structures_are_cleaned():
    raw = {"goal": "**Learn** Python", "steps": ["Try *SQL*", "a_b_c_d"]}
    assert clean_strings(raw) == {"goal": "Learn Python", "steps": ["Try SQL", ""]}


def test_normal_words_with_one_underscore_survive():
    assert plain_text("Use snake_case names") == "Use snake_case names"


def test_fit_sentences_trims_only_at_a_sentence_end():
    from app.services.text_clean import fit_sentences

    text = "I used your grades and goals. I did not see your test scores yet. You told me you want to focus on college prep and to"

    out = fit_sentences(text, 80)

    assert out == "I used your grades and goals. I did not see your test scores yet."
    assert fit_sentences("Short one.", 80) == "Short one."
    # A single long finished sentence is kept whole, never cut.
    long_one = "This sentence is longer than the limit but it is finished."
    assert fit_sentences(long_one, 20) == long_one


def test_plan_fields_are_trimmed_at_sentence_ends():
    from app.services import plan_service

    content = {
        "based_on": "I used your grades and clubs. You still need service hours and a test plan. I will help you focus on college prep and to",
        "summary": "x",
        "next_steps": [{"title": "t", "why": "Your A in math is strong. " * 12 + "It keeps going and", "how": "ok"}],
        "this_year": [{"period": "p", "steps": [{"text": "Join the club. " * 12 + "Then dr", "how": "ok"}]}],
    }

    plan_service._fit_lengths(content)

    assert content["based_on"].endswith("test plan.") and len(content["based_on"]) <= 240
    assert content["next_steps"][0]["why"].endswith(".") and len(content["next_steps"][0]["why"]) <= 220
    assert content["this_year"][0]["steps"][0]["text"].endswith(".")
