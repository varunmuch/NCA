"""chat-quality 7a: sourced pay, growth and education on career summaries (null when missing)."""

from app.services import career_catalog

FIELDS = {"median_pay_us", "median_pay_fl", "growth_pct", "education", "source", "as_of"}


def test_summary_carries_sourced_numbers(monkeypatch):
    facts = {"wages": {"national": {"annual_median": 62960.0}, "florida": {"annual_median": 61660.0}}, "outlook": {"growth_percent": -1.7}, "education": {"typical_entry": "Bachelor's degree"}, "sources": {"wages": {"name": "BLS OEWS"}}, "retrieved": "2026-10-21"}
    monkeypatch.setattr(career_catalog, "career_facts", lambda slug: facts)
    out = career_catalog.sourced_numbers("graphic-designers")
    assert FIELDS <= set(out) and out["growth_pct"] == -1.7 and out["median_pay_fl"] == 61660.0 and out["as_of"] == "2026-10-21"


def test_missing_data_is_null_not_invented(monkeypatch):
    monkeypatch.setattr(career_catalog, "career_facts", lambda slug: None)
    out = career_catalog.sourced_numbers("nothing")
    assert FIELDS <= set(out) and all(out[k] is None for k in FIELDS)


def test_real_catalog_summary_has_the_fields():
    career = career_catalog.get_career("graphic-designers") or career_catalog.search_careers(query="designer")["careers"][0]
    assert FIELDS <= set(career_catalog.summary(career))
