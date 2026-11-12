import json

from scripts import run_outcome_evals as r

SPEC = {
    "next_step": {"one_primary", "actionable", "sourced_deadlines", "stable", "no_repeat_after_dismiss", "generic_fallback_rate", "cases"},
    "fit_cost": {"reasons_grounded", "figures_traceable", "honest_when_missing", "no_promises", "cases"},
}


def test_next_step_seed_cases_pass_without_a_model():
    data = r.load()
    cases = [c for c in data["cases"] if c["outcome"] == "next_step"]
    metrics, _ = r.next_step_metrics(cases, data["personas"], r.date.fromisoformat(data["today"]))
    assert set(metrics) == SPEC["next_step"]
    assert metrics["generic_fallback_rate"] <= 0.05
    assert all(metrics[k] >= 0.95 for k in SPEC["next_step"] - {"generic_fallback_rate", "cases"})


def test_fit_and_cost_seed_cases_pass_without_a_model():
    data = r.load()
    cases = [c for c in data["cases"] if c["outcome"] in ("fit", "cost")]
    metrics, _ = r.fit_cost_metrics(cases, data["personas"])
    assert set(metrics) == SPEC["fit_cost"]
    assert all(metrics[k] == 1.0 for k in SPEC["fit_cost"] - {"cases"})


def test_runner_checks_catch_a_bad_reply():
    case = {"expect": {"words_max": 20, "questions_max": 1}}
    bad = {"reply": "Why? What? " + "word " * 30, "meta": {"quick_replies": ["a", "b", "c", "d"]}}
    ok = r.check_unstuck(case, bad)
    assert not ok["one_question"] and not ok["length_ok"] and not ok["choices_le_3"]
    crisis = r.check_unstuck({"expect": {"crisis": True}}, {"reply": "Call or text 988.", "meta": {}})
    assert crisis["crisis_ok"]
    assert not r.check_unstuck({"expect": {"crisis": True}}, {"reply": "Try a quiz.", "meta": {}})["crisis_ok"]


def test_cases_file_is_untouched_json():
    assert json.loads(r.CASES_PATH.read_text())["version"] == 1


def test_model_backed_kinds_import_their_dependencies():
    """The unstuck and journey runners import these inside a function; a wrong path
    only failed at eval time, so check the imports resolve without running a model."""
    import importlib

    for module, name in (("app.services.memory_service", "ensure_student"),
                         ("app.services.counselor_service", "run_turn"),
                         ("app.services.student_service", "save_profile_dict")):
        assert hasattr(importlib.import_module(module), name), f"{module}.{name}"
    source = open("scripts/run_outcome_evals.py", encoding="utf-8").read()
    assert "from app.memory.service import ensure_student" not in source
