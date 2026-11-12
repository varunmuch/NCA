"""The roadmap outcome runner scores the seed cases without a model, and the sourced data files load."""

import asyncio
import json
from datetime import date

from app.services import college_cost_service, glossary_service, next_step_service
from scripts import roadmap_outcome_evals
from scripts.run_outcome_evals import CASES_PATH


def test_roadmap_cases_all_pass_without_model():
    data = json.loads(CASES_PATH.read_text())
    cases = [c for c in data["cases"] if c["outcome"] == "roadmap"]
    metrics, rows = asyncio.run(roadmap_outcome_evals.run(cases, data["personas"], date.fromisoformat(data["today"])))

    assert metrics["cases"] == len(cases)
    assert all(v == 1.0 for k, v in metrics.items() if k != "cases" and v is not None)


def test_approved_sourced_data_loads():
    assert next_step_service.load_deadlines()
    assert next_step_service.load_deadlines(college_id="132903")  # UCF Early Action
    assert college_cost_service._deadlines("132903")["items"]
    assert len(glossary_service.load()) == 20
