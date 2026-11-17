"""Plan steps keep their own reason, run in time order and stay age-appropriate; scholarship lists stay clean."""

from app.services import grounding, plan_service, scholarship_lookup


def course_pathway():
    return {
        "courses": [
            {"course": "Applied Engineering Technology 1", "grade": "10th grade", "why": "It is the first class on the engineering path."},
            {"course": "Chemistry 1 Honors", "grade": "9th grade", "why": "Chemistry is the base for chemical engineering."},
        ]
    }


def test_swapped_class_step_gets_its_own_why():
    content = {
        "pathway": course_pathway(),
        "this_year": [],
        "next_steps": [
            {"title": "Ask your counselor about engineering classes", "why": "You joined the Engineering Club.", "how": "x", "resource": None},
            {"title": "Talk to your counselor about chemistry classes", "why": "Plan for the PSAT.", "how": "y", "resource": None},
        ],
        "next_three_actions": ["a", "b"],
    }
    plan_service.replace_counselor_referrals(content)

    for step in content["next_steps"]:
        assert "Club" not in step["why"] and "PSAT" not in step["why"]
        assert step["title"].startswith("Request ")

    assert content["next_three_actions"] == [step["title"] for step in content["next_steps"]]


def test_steps_ordered_current_grade_before_later():
    content = {
        "next_steps": [
            {"title": "Request Applied Engineering Technology 1 in 10th grade when you pick classes", "why": "a"},
            {"title": "Log service hours", "why": "b"},
            {"title": "Request Chemistry 1 Honors in 9th grade when you pick classes", "why": "c"},
        ]
    }
    plan_service.order_steps(content, "9th grade")

    assert [step["why"] for step in content["next_steps"]] == ["b", "c", "a"]
    assert content["next_three_actions"][-1].endswith("pick classes") and "10th" in content["next_three_actions"][-1]


def opportunities():
    return [
        {"id": "sciolympiad", "section": "programs", "section_label": "Clubs", "title": "Science Olympiad", "url": "https://soinc.org", "description": "Team science contests."},
    ]


def test_plant_volunteering_swapped_for_9th_grader():
    content = {
        "next_steps": [
            {"title": "Volunteer at a local chemical processing plant or manufacturing facility to gain hands-on experience", "why": "w", "how": "h", "resource": None},
        ],
        "this_year": [{"period": "This fall", "steps": [{"text": "Intern at a hospital lab", "how": "", "resource": None}]}],
    }
    replaced = plan_service.keep_age_appropriate(content, opportunities(), "9th grade")

    assert len(replaced) == 2
    assert content["next_steps"][0]["title"] == "Explore Science Olympiad"
    assert content["next_steps"][0]["resource"]["url"] == "https://soinc.org"
    assert "plant" not in str(content).lower()


def test_site_work_kept_for_older_student_and_for_program_for_their_age():
    older = {"next_steps": [{"title": "Volunteer at a hospital", "why": "", "how": "", "resource": None}]}
    assert plan_service.keep_age_appropriate(older, opportunities(), "11th grade") == []

    teen = {"id": "teen", "section": "programs", "section_label": "Programs", "title": "Teen Volunteers", "url": "https://t.org", "description": "Open to 9th graders.", "tags": []}
    approved = {"next_steps": [{"title": "Volunteer at a hospital", "why": "", "how": "", "resource": "teen"}]}
    plan_service._attach_opportunities(approved, [teen])
    assert "tags" not in approved["next_steps"][0]["resource"]
    assert plan_service.keep_age_appropriate(approved, [teen], "9th grade") == []


def test_removed_award_leaves_no_stray_number_or_orphan_detail():
    def edit(sentence):
        return None if "Bad" in sentence else sentence

    reply = "Options:\n1. Good one.\n2. **Bad Award**\n   Gives money.\n3. **Bad Two**\n4. Good four."
    out = grounding.edit_sentences(reply, edit)

    assert out == "Options:\n1. Good one.\n2. Good four."
    assert grounding.tidy_markup("1. Good.\n2. **\n3.") == "1. Good."


def test_sources_list_only_named_awards():
    url = "https://www.fsu.edu/aid"
    awards = [
        {"name": "FSU Garnet Scholarship", "source_url": url, "as_of": "2026-10-26", "origin": "cache"},
        {"name": "FSU Presidential Scholars", "source_url": url, "as_of": "2026-10-26", "origin": "cache"},
    ]
    reply = f"You may look at the FSU Garnet Scholarship ({url})."
    titles = [source["title"] for source in scholarship_lookup.cited_sources(reply, awards)]

    assert titles == ["FSU Garnet Scholarship"]

    kept = scholarship_lookup.prune_cited("Only the FSU Garnet Scholarship.", [{"id": "SCH1", "title": "FSU Garnet Scholarship", "url": url}, {"id": "SCH2", "title": "FSU Presidential Scholars", "url": url}], awards)
    assert [source["id"] for source in kept] == ["SCH1"]


def test_no_replacement_available_keeps_three_steps():
    content = {"next_steps": [{"title": "Intern at a chemical plant", "why": "", "how": "", "resource": None}] + [{"title": f"Step {i}", "why": "w", "how": "h"} for i in range(2)]}
    plan_service.keep_age_appropriate(content, [], "9th grade")

    assert len(content["next_steps"]) == 3 and "plant" not in str(content)


def test_pathway_site_work_sentence_removed_for_9th_grader():
    pathway = {"certifications": [{"name": "X", "why": "Good start. Volunteer at a chemical plant this summer."}]}
    plan_service.clean_pathway_site_work(pathway, "9th grade")

    assert pathway["certifications"][0]["why"] == "Good start."


def test_grade_forms():
    assert plan_service._step_grade({"title": "Take Chemistry in grade 10"}) == 10
    assert plan_service._step_grade({"title": "Take Chemistry in 10th-grade"}) == 10


def test_trusted_adult_detail_line_survives_removed_item():
    reply = "1. **FIU Merit**: big award.\n   - Talk to a trusted adult or your school counselor about how you feel.\n2. Good."
    out = grounding.edit_sentences(reply, lambda sentence: None if "FIU Merit" in sentence or "big award" in sentence else sentence)

    assert "trusted adult" in out


def test_sourced_award_in_indented_sub_bullet_survives():
    from app.services import scholarship_answers

    awards = [{"name": "Presidential Scholarship", "for": "", "source_url": "https://admissions.ufl.edu/cost-and-aid/scholarships/", "as_of": "2026-10-26", "origin": "cache"}]
    reply = "Here are some:\n1. UF:\n   - Presidential Scholarship helps with costs.\n   Presidential Scholarship is for strong students."
    out, removed = scholarship_answers.remove_unsourced_awards(reply, awards)

    assert out == reply and not removed
    assert [source["title"] for source in scholarship_lookup.cited_sources(out, awards)] == ["Presidential Scholarship"]
    assert len(scholarship_lookup.prune_cited(out, [{"id": "SCH1", "title": "Presidential Scholarship", "url": "u"}], awards)) == 1


def test_sourced_sub_bullet_stays_when_parent_item_is_removed():
    reply = "1. **Fake Award**: big money.\n   - Presidential Scholarship at UF.\n   Gives money."
    out = grounding.edit_sentences(reply, lambda sentence: None if "Fake Award" in sentence or "big money" in sentence else sentence)

    assert "Presidential Scholarship" in out and "Gives money" not in out


def test_scholarship_question_never_becomes_page_menu():
    from app.services import record_updates

    raw = {"actions": [{"action": "open_page", "value": "scholarships", "evidence": "scholarships"}]}
    message = "What scholarships could help me pay for college if I want to be a process engineer?"

    assert record_updates.validate_actions(raw, message) == []
    assert record_updates.validate_actions({"actions": [{"action": "open_page", "value": "quiz", "evidence": "open the quiz"}]}, "Open the quiz") != []
