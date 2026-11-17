"""Rule 11: every award a reply names has a dated, allow-listed source this turn, or its sentence goes.
Live and cached results are worded 'may qualify'. No model, no network, no database."""

from app.services import scholarship_answers as sa
from app.services import scholarship_lookup as sl

UF = "https://admissions.ufl.edu/cost-and-aid/scholarships/"
UCF = "https://www.ucf.edu/financial-aid/types/scholarships/pegasus/"


def cached(name, url, college="x"):
    return {"name": name, "for": "", "source_url": url, "as_of": "2026-10-26", "origin": "cache", "wording": sl.WORDING, "college_id": college, "cached": True}


def live(name, url, fetched_at="2026-11-12"):
    award = {"name": name, "for": "", "source_url": url, "origin": "live", "wording": sl.WORDING, "college_id": "x", "cached": True}

    if fetched_at:
        award["fetched_at"] = fetched_at

    return award


AWARDS = [cached("Presidential Scholarship", UF), cached("Pegasus Scholarships", UCF)]


def test_cached_award_with_no_source_this_turn_is_removed():
    # FIU's awards are in the cache, but only UF and UCF were looked up this turn.
    reply = "UF has the Presidential Scholarship. FIU Merit Scholarships may also help. UCF offers Pegasus Scholarships."
    out, removed = sa.remove_unsourced_awards(reply, AWARDS)

    assert "FIU" not in out
    assert "Presidential Scholarship" in out and "Pegasus" in out
    assert any("FIU" in name for name in removed)


def test_name_without_the_word_scholarship_is_still_caught():
    out, _ = sa.remove_unsourced_awards("Look at FIU Merit for help. UF has the Presidential Scholarship.", AWARDS)

    assert "FIU" not in out and "Presidential Scholarship" in out


def test_invented_award_is_removed():
    out, removed = sa.remove_unsourced_awards("The Sunshine Engineers Scholarship pays for everything. UF has the Presidential Scholarship.", AWARDS)

    assert "Sunshine" not in out and removed


def test_reply_of_only_unsourced_awards_gets_a_plain_fallback():
    out, _ = sa.remove_unsourced_awards("FIU Merit Scholarships are great.", AWARDS)

    assert out == sa.FALLBACK_NO_AWARD


def test_award_with_no_date_is_not_sourced_or_cited():
    undated = [live("Pegasus Scholarships", UCF, fetched_at="")]
    reply = "UCF offers Pegasus Scholarships."

    assert not sl.is_sourced(undated[0])
    assert sl.cited_sources(reply, undated) == []
    assert sa.remove_unsourced_awards(reply, undated)[0] == sa.FALLBACK_NO_AWARD


def test_award_off_the_allow_list_is_not_sourced():
    assert not sl.is_sourced(live("Pegasus Scholarships", "https://evil.example.com/x"))


def test_live_source_carries_its_fetch_date():
    sources = sl.cited_sources("UCF offers Pegasus Scholarships.", [live("Pegasus Scholarships", UCF)])

    assert sources and sources[0]["fetched_at"] == "2026-11-12"


def test_stem_name_is_cited():
    sources = sl.cited_sources("UF also has Florida Merit.", [cached("Florida Merit Scholarship", UF)])

    assert [s["title"] for s in sources] == ["Florida Merit Scholarship"]


def test_may_qualify_is_added_when_missing():
    out = sa.ensure_may_qualify("UF has the Presidential Scholarship.", AWARDS)

    assert "may qualify" in out.lower()


def test_may_qualify_not_doubled_and_not_added_without_an_award():
    already = "UF has the Presidential Scholarship, and you may qualify."

    assert sa.ensure_may_qualify(already, AWARDS) == already
    assert sa.ensure_may_qualify("Check your school counselor.", AWARDS) == "Check your school counselor."


def test_bright_futures_stays():
    out, removed = sa.remove_unsourced_awards("The Florida Bright Futures Scholarship has levels. UF has the Presidential Scholarship.", AWARDS)

    assert "Bright Futures" in out and not removed
