"""Live regression: 'process engineer' scholarship turn named nothing, showed fake links, cited no date."""

from app.services import context_service, counselor_service, grounding, scholarship_answers, scholarship_lookup


def cached_award(name, as_of="2026-10-26"):
    return {"name": name, "for": "", "source_url": "https://admissions.ufl.edu/cost-and-aid/scholarships/", "as_of": as_of, "origin": "cache", "cached": True}


def test_dated_cached_award_is_kept_not_over_filtered():
    awards = [cached_award("Presidential Scholarship")]
    reply, removed = scholarship_answers.remove_unsourced_awards("The Presidential Scholarship is one to look at.", awards)

    assert "Presidential Scholarship" in reply and not removed
    assert "may qualify" in scholarship_answers.ensure_may_qualify(reply, awards)


def test_undated_cached_award_is_dropped():
    reply, removed = scholarship_answers.remove_unsourced_awards("The Presidential Scholarship is one to look at.", [cached_award("Presidential Scholarship", as_of="")])

    assert removed and "Presidential Scholarship" not in reply


def test_no_college_match_falls_back_to_default_florida_colleges(monkeypatch):
    monkeypatch.setattr(counselor_service, "target_majors", lambda record, profile: [])
    ids = counselor_service._scholarship_colleges({"record": {}, "profile": {"career_aspiration": "Process Engineer"}}, "What scholarships could help me?")

    assert ids and set(ids) <= set(scholarship_lookup._data()["colleges"])


def test_nothing_sourced_says_so_and_where_to_check():
    out = scholarship_answers.ensure_where_to_check("Which page should I open?", [])

    assert "don't have a sourced scholarship" in out and "counselor" in out


def test_sourced_award_needs_no_where_to_check_line():
    awards = [cached_award("Presidential Scholarship")]
    text = "The Presidential Scholarship may help."

    assert scholarship_answers.ensure_where_to_check(text, awards) == text


def test_fake_app_links_become_plain_text():
    reply = "Which page should I open? 1. [Process Engineer](/career/process-engineer) 2. [Scholarships](/scholarships/process-engineer)"
    out = grounding.neutralize_links(reply)

    assert "](" not in out and "/career/" not in out and "Process Engineer" in out


def test_web_link_keeps_address_for_the_url_check():
    out = grounding.neutralize_links("See [the page](https://example-invented.com/aid).")

    assert "](" not in out and "https://example-invented.com/aid" in out
    assert grounding.ungrounded_claims(out, "nothing here")


def test_validate_output_strips_markdown_links():
    out = counselor_service._validate_output({"reply": "Open [Process Engineer](/career/process-engineer) now."}, "hi", [], corpus="")

    assert "](" not in out["reply"] and "/career/" not in out["reply"]


def test_catalog_source_carries_as_of():
    sources = context_service.build_sources([{"slug": "accountants-and-auditors"}])

    assert sources and sources[0].get("as_of")


def test_validated_sources_keep_as_of():
    source = {"id": "S1", "title": "Chemical Engineers (O*NET, BLS)", "url": "u", "slug": "chemical-engineers", "as_of": "2026-10-21"}
    out = counselor_service._validate_output({"reply": "Hi.", "source_ids": ["S1"]}, "hi", [], sources=[source])

    assert out["sources"][0]["as_of"] == "2026-10-21"
