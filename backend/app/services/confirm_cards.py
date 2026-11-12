"""
Confirm cards: one tap to make what a student said official ("Make Registered Nurses my goal",
"Make this my next step"). Built in code from catalog data and Home's own step, never from model
text, and stored in that reply's metadata. Nothing changes until the student taps it.
The caller never builds one for a care or distress turn.
"""

from app.services import career_catalog, career_expansion, next_step_service, text_clean

STEP_FIELDS = ("id", "kind", "title", "why", "how", "minutes", "done_when", "href", "cta")


def _same_career(goal: str, slug: str) -> bool:
    return bool(goal.strip()) and slug in career_catalog.named_careers(goal)


def _catalog_match(phrase: str) -> dict | None:
    """A catalog career the phrase names, or the one career a plain search finds ("nurse"). Two or more: no guess."""

    slugs = career_catalog.named_careers(phrase)

    if slugs:
        return career_catalog.get_career(slugs[0])

    found = career_catalog.search_careers(query=phrase)
    results = found.get("careers") or found.get("results") or []

    return career_catalog.get_career(results[0]["slug"]) if len(results) == 1 else None


def goal_card(text: str, current_goal: str) -> dict | None:
    """A goal the student states that code matches to one catalog career. None if it is already their goal."""

    for phrase in career_expansion.goal_phrases(text):
        career = _catalog_match(phrase)

        if career is None:
            continue

        if _same_career(current_goal or "", career["slug"]):
            return None

        return {"kind": "goal", "slug": career["slug"], "title": career["title"], "previous": current_goal or ""}

    return None


def next_step_card(text: str, reply: str, step: dict | None, allow: str = "") -> dict | None:
    """
    The student asked what to do next and the finished reply names Home's step: offer to pin it.
    The step must be in the reply as it was validated and scrubbed, so the card never carries more than the reply says.
    """

    if not step or not next_step_service.asks_next_step(text):
        return None

    if step.get("id") == next_step_service.FALLBACK_ID or str(step.get("id", "")).startswith("chat:"):
        return None

    title = text_clean.clean_paragraph(text_clean.strip_foreign(str(step.get("title") or ""), allow)).strip().rstrip(".")

    if not title or title.lower() not in reply.lower():
        return None

    return {"kind": "next_step", "title": title, "step": {key: step[key] for key in STEP_FIELDS if key in step} | {"title": title}}


def build(text: str, reply: str, current_goal: str, footer_step: dict | None, allow: str = "") -> dict | None:
    """At most one card: a stated goal first, else the next step."""

    return goal_card(text, current_goal) or next_step_card(text, reply, footer_step, allow)
