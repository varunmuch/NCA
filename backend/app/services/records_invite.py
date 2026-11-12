"""
Records invite (guided-flow 7): once a student has a goal or a plan and no transcript and/or resume,
chat and My Path offer one code-built card asking for them "so suggestions fit you".
Built from the student's own record only, never from model text. It never shows for an
undecided student (discovery comes first), and the chat caller never builds it on a care turn.
"""

HREF = "/profile?tab=documents"
KINDS = ("transcript", "resume")


def missing_documents(record: dict) -> list[str]:
    """Which of transcript and resume the record still lacks, in a fixed order."""

    keys = {item.get("key") for item in (record or {}).get("missing") or []}

    return [kind for kind in KINDS if kind in keys]


def has_goal(profile: dict) -> bool:
    return bool(str((profile or {}).get("career_aspiration") or "").strip())


def invite(profile: dict, record: dict, *, has_plan: bool, chat: bool) -> dict | None:
    """The invite, or None. In chat an undecided student (no goal, no quiz result) never gets it, even with a plan."""

    missing = missing_documents(record)

    if not missing or not (has_goal(profile) or has_plan):
        return None

    if chat:
        from app.services.next_step_service import is_undecided

        if is_undecided(profile or {}):
            return None

    return {"kind": "records_invite", "missing": missing, "href": HREF}


def public(item: dict | None) -> dict:
    """The shape My Path returns: always present, so the page needs no null check."""

    return {"show": bool(item), "missing": list((item or {}).get("missing") or [])}
