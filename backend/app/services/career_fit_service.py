"""
"Why this fits you": reasons a career matches one student, and the one
concrete next action offered when they save it.

Why a separate service: every reason must point at something the student
gave us (quiz result, confirmed fact, class, resume item) and say where it
came from. The model never writes these; they are built from the catalog and
the student's own record, then checked by `validate_reasons` before anyone
sees them. Nothing here says a career is right or wrong for the student.
"""

import re

from app.services import career_catalog, school_courses

# Fact and profile categories that count as "you told us".
TOLD_CATEGORIES = ("interests", "hobbies", "favorite_subjects", "activities", "strengths", "career_interests")
# Short noun phrase shown as "From: ..." in the UI.
TOLD_SOURCES = {
    "interests": "your interests",
    "hobbies": "your hobbies",
    "favorite_subjects": "your favorite subjects",
    "activities": "your activities",
    "strengths": "your strengths",
    "career_interests": "your career interests",
}
RESUME_KEYS = {
    "activities": "activity",
    "projects": "project",
    "skills": "skill",
    "volunteering": "volunteering",
    "leadership": "leadership",
    "work_experience": "job",
}
QUIZ_MIN = 50
MAX_REASONS = 3

# Words that sell instead of explain. A reason containing one is dropped.
HYPE = ("you'll love", "you will love", "perfect for you", "perfect fit", "meant for", "destined", "you're made for", "ideal for you")

NO_SIGNAL_MESSAGE = (
    "I don't have much to go on yet. Take the interest quiz or tell me what you enjoy, and I can show why a career might fit."
)


def build_evidence(profile: dict, facts: list[dict], record: dict) -> list[dict]:
    """Everything the student gave, each item with its source label."""

    items: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, text: str, source: str) -> None:
        text = str(text or "").strip()
        key = (kind, text.lower())

        if text and key not in seen:
            seen.add(key)
            items.append({"kind": kind, "text": text, "source": source})

    for kind, value in (profile.get("interest_scores") or {}).items():
        if isinstance(value, (int, float)) and value >= QUIZ_MIN and kind in career_catalog.INTEREST_LABELS:
            add("quiz", kind, "your quiz")

    for fact in facts:
        if fact.get("status") == "confirmed" and fact.get("category") in TOLD_CATEGORIES:
            add("fact", fact["value"], TOLD_SOURCES[fact["category"]])

    for key in TOLD_CATEGORIES:
        for value in profile.get(key) or []:
            add("fact", value, TOLD_SOURCES[key])

    academics = record.get("academics") or {}
    names = [course.get("name", "") for course in academics.get("courses") or []]
    names += academics.get("in_progress") or []

    for name in names:
        add("course", name, f"your {name} class")

    for key in RESUME_KEYS:
        for value in (record.get("resume") or {}).get(key) or []:
            add("resume", value if isinstance(value, str) else str(value.get("name") or value.get("title") or ""), "your resume")

    return items


async def evidence_for(student_id: str) -> list[dict]:
    """The student's own evidence (always filtered by their id)."""

    from app.services import student_record
    from app.services.student_service import get_profile_dict, list_facts

    profile = await get_profile_dict(student_id)
    record = await student_record.build_record(student_id, profile)
    return build_evidence(profile, await list_facts(student_id), record)


def _subjects_in(text: str) -> set[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return {career_catalog.SUBJECT_SYNONYMS[word] for word in words if word in career_catalog.SUBJECT_SYNONYMS}


def _interests_in(text: str) -> set[str]:
    words = re.findall(r"[a-z]+", text.lower())
    return {career_catalog.INTEREST_SYNONYMS[word] for word in words if word in career_catalog.INTEREST_SYNONYMS}


def _check_note(career: dict, reasons: list[dict]) -> str:
    """One honest thing to check. From the career's own preparation data, never a promise."""

    prep = (career.get("education_summary") or career.get("preparation") or "").strip()

    if reasons and all(reason["kind"] == "quiz" for reason in reasons):
        return "Your quiz shows what you enjoy, not what you're good at yet. Watch a video or ask someone who does this job."

    if prep:
        return f"Check the training: {prep.rstrip('.')}. Make sure that path sounds okay to you."

    return "Check what a normal day looks like. Ask someone who does this job."


def reasons_for(career: dict, evidence: list[dict]) -> dict:
    """2 to 3 grounded reasons plus a check-this note, or an honest 'not enough to go on'."""

    reasons: list[dict] = []
    used: set[str] = set()

    def add(kind: str, text: str, item: dict) -> None:
        if item["text"].lower() in used or len(reasons) >= MAX_REASONS:
            return

        used.add(item["text"].lower())
        reasons.append({"text": text, "source": item["source"], "evidence": item["text"], "kind": kind})

    quiz_types = [item for item in evidence if item["kind"] == "quiz"]

    def add_quiz(limit: int) -> None:
        added = 0

        for interest in career.get("interests") or []:
            for item in quiz_types:
                if item["text"] == interest and added < limit:
                    label = career_catalog.INTEREST_LABELS[interest].lower()
                    before = len(reasons)
                    add("quiz", f"This job involves {label}, which your quiz rated high.", item)
                    added += len(reasons) - before

    add_quiz(1)  # one quiz reason first, so a course or something they told us gets a place too

    for item in evidence:
        if item["kind"] == "quiz":
            continue

        shared = _subjects_in(item["text"]) & set(career.get("subjects") or [])

        if shared:
            subject = min(shared)
            add(item["kind"], f"It uses {subject}, which comes up in {item['source']}: “{item['text']}”.", item)

    for item in evidence:
        if item["kind"] == "quiz":
            continue

        shared = _interests_in(item["text"]) & set(career.get("interests") or [])

        if shared:
            label = career_catalog.INTEREST_LABELS[min(shared)].lower()
            add(item["kind"], f"It involves {label}, like “{item['text']}” ({item['source']}).", item)

    add_quiz(MAX_REASONS)  # any room left goes to more quiz results

    reasons = [reason for reason in reasons if not any(phrase in reason["text"].lower() for phrase in HYPE)]

    if not reasons:
        return {"reasons": [], "check_this": "", "little_to_go_on": True, "message": NO_SIGNAL_MESSAGE, "suggest": "quiz"}

    return {"reasons": reasons, "check_this": _check_note(career, reasons), "little_to_go_on": False, "message": "", "suggest": ""}


def validate_reasons(result: dict, evidence: list[dict]) -> bool:
    """True only when every reason names a source and real evidence from the student's own items."""

    known = {(item["text"], item["source"]) for item in evidence}

    return all(
        reason.get("source")
        and (reason.get("evidence"), reason["source"]) in known
        and not any(phrase in reason["text"].lower() for phrase in HYPE)
        for reason in result["reasons"]
    )


def for_matches(careers: list[dict], evidence: list[dict]) -> list[dict]:
    """Add `fit` to each match (the /careers/for-me response)."""

    return [{**career, "fit": reasons_for(career, evidence)} for career in careers]


# ---------------------------------------------------------------- next action


def _video_for(career: dict) -> dict | None:
    from app.services import pathways

    found = pathways._videos()["data"].get(career.get("onet_code") or "")
    return found[0] if found else None


def _class_for(career: dict) -> str | None:
    subjects = [subject.lower() for subject in career.get("subjects") or []]

    for course in school_courses._data().get("courses") or []:
        if any(subject in course["name"].lower() for subject in subjects):
            return course["name"]

    return None


def next_action(career: dict) -> dict:
    """One concrete thing to do after saving: a video, else a class, else a person to ask."""

    title = career["title"]
    video = _video_for(career)

    if video:
        return {
            "kind": "video",
            "title": "Watch a day-in-the-life video",
            "why": f"A short video shows what the work of a {title.lower()} is really like.",
            "link": video["page"],
            "source": "CareerOneStop, U.S. Department of Labor",
            "minutes": 5,
        }

    course = _class_for(career)

    if course:
        return {
            "kind": "class",
            "title": f"Look up the class {course}"[:70],
            "why": f"It is a class connected to {title.lower()} work.",
            "link": "",
            "source": "NeoCity course catalog",
            "minutes": 10,
        }

    return {
        "kind": "person",
        "title": "Ask someone in this field three questions",
        "why": f"Hearing from a real {title.lower()} tells you things a website can't.",
        "link": "",
        "source": "",
        "minutes": 15,
    }


async def candidates_from_saved_careers(student_id: str, limit: int = 3) -> list[dict]:
    """
    Next Step candidates from the student's newest saved careers (called by
    next_step_service). Each is verb-first, 30 minutes or less, with no due
    date (nothing here is backed by a deadline source).
    """

    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.db.models import SavedCareer

    async with AsyncSessionLocal() as db:
        slugs = list(
            (
                await db.execute(
                    select(SavedCareer.career_slug)
                    .where(SavedCareer.student_id == student_id)
                    .order_by(SavedCareer.created_at.desc())
                    .limit(limit)
                )
            ).scalars().all()
        )

    out = []

    for slug in slugs:
        career = career_catalog.get_career(slug)

        if not career:
            continue

        action = next_action(career)
        out.append(
            {
                "id": f"saved-career:{slug}:{action['kind']}",
                "source": "saved_career",
                "career_slug": slug,
                "title": action["title"],
                "why": action["why"],
                "how": [],
                "minutes": action["minutes"],
                "done_when": f"You finished it and wrote one thing you noticed about {career['title'].lower()}.",
                "link": action["link"],
                "due": None,
                "importance": 0.3,
            }
        )

    return out
