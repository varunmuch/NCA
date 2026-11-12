"""
Yearly college cost and a side-by-side of up to three colleges.

Rule 11: every figure comes from a data row with a source and as_of. Today
the college file has one cost figure per college (the College Scorecard
average net price). It has no tuition, housing or fees, no scholarship
amounts and no deadlines, so those answers say "I don't have that" instead
of guessing. Scholarships are only ever worded "may qualify" and never
subtracted, because no amount is on file. If a college row later gains
`tuition`, `housing` or `fees` numbers, they are summed into a low-high
range here (each needs the file's source and as_of, which it inherits).
"""

from pathlib import Path

from app.services import college_match, service_hours

MAX_COMPARE = 3
MISSING = "I don't have that."
DEADLINES_PATH = Path(__file__).resolve().parents[1] / "data" / "deadlines.json"
COMPONENTS = ("tuition", "housing", "fees")


def _source() -> dict:
    return college_match._colleges()["source"]


def _as_of() -> str:
    return _source().get("retrieved", "")


def _cost(row: dict) -> dict:
    source = _source()
    base = {"source": source.get("name", ""), "url": source.get("url", ""), "as_of": _as_of()}
    parts = {key: row[key] for key in COMPONENTS if isinstance(row.get(key), (int, float))}
    net = row.get("net_price")

    if len(parts) == len(COMPONENTS) and base["as_of"]:
        total = sum(parts.values())
        return {**base, "kind": "list_price", "low": total, "high": total, "parts": parts, "missing": []}

    if isinstance(net, (int, float)) and base["as_of"]:
        return {
            **base,
            "kind": "average_net_price",
            "estimate": net,
            "low": None,
            "high": None,
            "note": "Average yearly price after aid for students who got aid. Your own price can be higher or lower.",
            "missing": [f"Tuition, housing and fees separately: {MISSING}"],
            "calculator_url": (row.get("admissions") or {}).get("price_calculator_url") or "",
        }

    return {**base, "kind": "unknown", "estimate": None, "low": None, "high": None, "missing": [f"Yearly cost: {MISSING}"]}


def _deadlines(college_id: str) -> dict:
    """Same loader and schema as the Next Step engine: only entries with source, url and as_of reach a student."""

    from app.services import next_step_service

    good = next_step_service.load_deadlines(DEADLINES_PATH, college_id=college_id)

    if good:
        return {"items": good, "missing": ""}

    return {"items": [], "missing": f"Application deadlines: {MISSING} Check the college's own page."}


def _what_would_change(record: dict) -> list[str]:
    hours = record.get("service_hours") or 0
    notes = []
    unmet = [goal for goal in service_hours._bright_futures_goals(hours) if goal["key"] in {"FMS", "FAS"} and not goal["met"]]

    if unmet:
        nearest = min(unmet, key=lambda goal: goal["left"])
        notes.append(
            f"{nearest['left']} more service hours would reach the {nearest['hours']}-hour mark for {nearest['name']} "
            "(grades and test scores count too)."
        )

    rules = college_match.scholarships_data()["state"]["bright_futures"]["levels"]
    sat = (record.get("tests") or {}).get("sat")

    if sat:
        higher = [level for level in rules if sat < level["sat"]]

        if higher:
            level = min(higher, key=lambda item: item["sat"])
            notes.append(f"A SAT of {level['sat']} (you have {sat}) is one of the ways to reach {level['name']}.")

    if not notes:
        notes.append("I don't have enough about your hours or test scores to say what would change this.")

    return notes


def estimate(college_id: str, record: dict) -> dict | None:
    """One college's cost, scholarships that may fit, and what would change it."""

    row = college_match.college(college_id)

    if row is None:
        return None

    cost = _cost(row)
    scholarships = college_match.college_scholarships(college_id)
    bright = record.get("bright_futures") or college_match.bright_futures(record)
    awards = [
        {"name": award["name"], "for": award["for"], "wording": "You may qualify."}
        for award in (scholarships or {}).get("awards", [])
    ]

    return {
        "id": row["id"],
        "name": row["name"],
        "url": row["url"],
        "yearly_cost": cost,
        "scholarships": {
            "may_qualify": awards,
            "how": (scholarships or {}).get("how", ""),
            "page": (scholarships or {}).get("page", ""),
            "source": f"{row['name']} financial aid page" if scholarships else "",
            "as_of": (scholarships or {}).get("retrieved", ""),
            "bright_futures": {
                "name": bright["name"],
                "summary": bright["summary"] + " You may qualify; the state decides.",
                "url": bright["url"],
                "source": bright["source"],
            },
            "amounts": f"Award amounts: {MISSING} They change each year, so check the official page.",
            "missing": [] if scholarships else [f"This college's scholarships: {MISSING}"],
        },
        "cost_after_scholarships": None,
        "cost_after_scholarships_note": "I can't subtract scholarships because I don't have award amounts. Any award is a maybe, not a promise.",
        "deadlines": _deadlines(college_id),
        "what_would_change": _what_would_change(record),
    }


def compare(ids: list[str], record: dict) -> dict:
    """Up to three colleges side by side. Unknown ids are listed, not guessed."""

    wanted = list(dict.fromkeys(i.strip() for i in ids if i.strip()))[:MAX_COMPARE]
    colleges, unknown = [], []

    for college_id in wanted:
        found = estimate(college_id, record)
        (colleges if found else unknown).append(found or college_id)

    return {"colleges": colleges, "unknown_ids": unknown, "max": MAX_COMPARE}
