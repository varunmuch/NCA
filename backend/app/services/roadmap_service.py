"""
Career roadmaps: everything a student needs to work toward one career.

Two layers:
- Curated resources (app/data/career_resources.json): real programs,
  scholarships, and learning sites. The model never writes URLs; it can only
  pick resource ids from this list (enforced by the JSON schema enum).
- A personalized roadmap generated from the student's context: goals from
  the next two weeks to five years out, what to learn, courses, majors,
  colleges to research, and online searches.

Roadmaps are cached per student and career, and can be turned into a
progress timeline so the short-term goals become checkable tasks.
"""

import hashlib
import json
import re
from datetime import date, datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import HTTPException
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.llm import background_json
from app.services import pathways, text_clean
from app.services import plan_stages, stale_dates
from app.db.models import CareerRoadmap, ProgressTimeline
from app.models.progress import ProgressTaskCreate, ProgressTimelineCreate
from app.services import career_catalog, college_cost_service, next_step_service, update_queue
from app.services.context_service import build_context, context_block
from app.services.progress_service import create_progress_task, create_progress_timeline


RESOURCES_PATH = Path(__file__).resolve().parents[1] / "data" / "career_resources.json"

# Schema key -> label. Each horizon is a required property (not an array
# item) because guided decoding does not enforce minItems.
HORIZON_KEYS = {
    "next_2_weeks": "Next 2 weeks",
    "this_semester": "This semester",
    "this_school_year": "This school year",
    "rest_of_high_school": "Rest of high school",
    "after_high_school": "After high school",
    "five_years_out": "5+ years out",
}

HORIZONS = list(HORIZON_KEYS.values())

# Horizons whose steps become progress tasks.
TRACKED_HORIZONS = HORIZONS[:3]

COURSE_KINDS = [
    "Core",
    "Honors",
    "AP",
    "IB",
    "Dual enrollment",
    "Career & technical (CTE)",
    "Elective",
    "Online (FLVS)",
]

COLLEGE_KINDS = [
    "State college / community college",
    "Public university",
    "Private college or university",
    "Technical college",
    "Apprenticeship",
    "Military / ROTC",
]

SEARCH_URLS = {
    "Khan Academy": "https://www.khanacademy.org/search?page_search_query={}",
    "Coursera": "https://www.coursera.org/search?query={}",
    "edX": "https://www.edx.org/search?q={}",
    "MIT OpenCourseWare": "https://ocw.mit.edu/search/?q={}",
    "freeCodeCamp": "https://www.freecodecamp.org/news/search/?query={}",
    "YouTube": "https://www.youtube.com/results?search_query={}",
}


@lru_cache(maxsize=1)
def _resources() -> dict:
    return json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))


def curated_resources(family: str) -> list[dict]:
    """Family-specific resources first, then general ones."""

    data = _resources()
    items = list(data["families"].get(family, [])) + list(data["general"])

    return [{**item, "section_label": data["sections"][item["section"]]} for item in items]


def _text(max_length: int) -> dict:
    return {"type": "string", "maxLength": max_length}


def _items(properties: dict, required: list[str], max_items: int) -> dict:
    return {
        "type": "array",
        "maxItems": max_items,
        "items": {"type": "object", "properties": properties, "required": required},
    }


def _picks(key: str, values: list[str], max_items: int, why_length: int = 220) -> dict:
    """An array whose key must be one of the official choices (none: empty array)."""

    if not values:
        return {"type": "array", "maxItems": 0, "items": {"type": "object"}}

    return _items({key: {"type": "string", "enum": values}, "why": _text(why_length)}, [key, "why"], max_items)


def _schema(resource_ids: list[str], found: dict) -> dict:
    return {
        "type": "object",
        "properties": {
            "headline": _text(200),
            "where_you_are": _text(500),
            "ladder": {
                "type": "object",
                "properties": {
                    key: {
                        "type": "object",
                        "properties": {
                            "goal": _text(140),
                            "steps": {"type": "array", "items": _text(240), "maxItems": 4},
                        },
                        "required": ["goal", "steps"],
                    }
                    for key in HORIZON_KEYS
                },
                "required": list(HORIZON_KEYS),
            },
            "what_to_learn": _items(
                {"topic": _text(80), "why": _text(200), "how": _text(200)},
                ["topic", "why", "how"],
                6,
            ),
            # Courses, majors, certifications and colleges come from official
            # lists (pathways.py); the model only picks and explains.
            "high_school_courses": _picks("course", found["courses"], 7),
            "college_majors": _picks("cip", [major["cip"] for major in found["majors"]], 4),
            "certifications": _picks("id", [cert["id"] for cert in found["certifications"]], 3),
            "online_learning": _items(
                {
                    "topic": _text(80),
                    "provider": {"type": "string", "enum": list(SEARCH_URLS)},
                    "search": _text(60),
                    "why": _text(160),
                },
                ["topic", "provider", "search", "why"],
                5,
            ),
            "college_options": _picks("id", [college["id"] for college in found["colleges"]], 6),
            "picked_resources": _items(
                {"id": {"type": "string", "enum": resource_ids}, "why": _text(180)},
                ["id", "why"],
                8,
            ),
            "first_step": _text(170),
        },
        "required": [
            "headline",
            "where_you_are",
            "ladder",
            "what_to_learn",
            "high_school_courses",
            "college_majors",
            "certifications",
            "online_learning",
            "college_options",
            "picked_resources",
            "first_step",
        ],
    }


ROADMAP_PROMPT = """You build a step-by-step career roadmap for a high school student at NeoCity Academy, a public STEM magnet high school in Kissimmee, Florida (Osceola County). Many students have no idea how to get from where they are to a career, so make the path concrete. You are an AI; this is a starting point the student can change.

Rules:
- Use the O*NET career facts for what the job requires. Connect steps to the student's real grade, interests, courses, activities, and goals from the context, and name the connection.
- Plain text only in every field: no Markdown, no asterisks, no field names or underscores. Each step is one complete sentence.
- If the grade is unknown, assume they could be in any grade and write steps that work for grades 9-12; say so in where_you_are.
- ladder: fill every horizon, from next_2_weeks to five_years_out, with a goal and 2-4 steps. Early steps are small, specific, and doable this week (start with a verb). Later steps describe the education/training route and first jobs. Include more than one route (college, state/community college, apprenticeship, military, certificates) when realistic.
- what_to_learn: the knowledge and skills this career needs that a teenager can start building now, and how.
- high_school_courses, college_majors, certifications, college_options: pick ONLY from the official lists at the end, by exact name, cip, or id. The app adds official details itself.
- high_school_courses: prefer the AP courses listed for this career and the math and science that lead to them; skip courses the transcript shows are done.
- certifications: put first the ones marked as needing no degree or long work experience.
- online_learning: free topics to study, with a short search phrase for that provider.
- college_options: 4 to 6 Florida colleges, including at least one state college (2-year) for the start-there-then-transfer route; favor schools near NeoCity when they fit. Begin each why with that college's name and talk only about it. Never call a school top, strong, competitive, excellent, or prestigious, and never state rankings, costs, or requirements.
- picked_resources: choose the resources from the list below that best fit this student and career, and say why each fits them. Include at least two scholarships or fellowships when any fit. Only pick resources limited to a gender, ethnicity, or income level when the context clearly says the student qualifies.
- headline: one short, motivating sentence in "you" form, without the student's name (e.g. "You can start building toward nursing this week.").
- first_step: the single best thing to do today.
- Do not invent salaries, statistics, deadlines, award amounts, or program names. Be realistic about what grades mean for the goal.
- Write in clear, encouraging language a 9th grader understands. Always address the student as "you"."""


def _career_facts(career: dict) -> str:
    return (
        f"Career: {career['title']}\n"
        f"Also called: {', '.join(career['sample_titles'])}\n"
        f"Description: {career['description']}\n"
        f"Typical tasks: {'; '.join(career['tasks'])}\n"
        f"Important knowledge: {', '.join(career['knowledge'])}\n"
        f"Skills: {', '.join(career['skills'])}\n"
        f"High school subjects: {', '.join(career['subjects'])}\n"
        f"Typical preparation: {career['preparation']}. {career['education_summary']}"
    )


def _resource_list(resources: list[dict]) -> str:
    return "\n".join(
        f"- {item['id']}: {item['title']} ({item['section_label']}) — {item['description']}"
        for item in resources
    )


# Free-text fields inside roadmap list items (ids and enums are left alone).
PROSE_FIELDS = ("topic", "why", "how", "course", "major", "name")


COLLEGE_KIND_LABELS = {
    ("Public", "4-year"): "Public university",
    ("Public", "2-year"): "State college / community college",
    ("Private nonprofit", "4-year"): "Private college or university",
    ("Private nonprofit", "2-year"): "Private college or university",
}


def _official_picks(content: dict, found: dict) -> None:
    """Replace the model's picks with official names and details."""

    picks = pathways.attach(
        {
            "summary": "",
            "courses": [{"course": item.get("course"), "grade": "", "why": item.get("why", "")} for item in content.get("high_school_courses") or []],
            "majors": content.get("college_majors") or [],
            "colleges": content.get("college_options") or [],
            "certifications": content.get("certifications") or [],
        },
        found,
        text_clean.clean_paragraph,
    )

    content["high_school_courses"] = [
        {"course": item["course"], "kind": COURSE_KIND_LABELS.get(item["kind"], "Elective"), "why": item["why"]} for item in picks["courses"]
    ]
    content["college_majors"] = [{"major": item["title"], "why": item["why"]} for item in picks["majors"]]
    content["certifications"] = [
        {
            "name": item["name"],
            "organization": item["organization"],
            "url": item["url"],
            "beginner_friendly": item["beginner_friendly"],
            "why": item["why"],
        }
        for item in picks["certifications"]
    ]
    content["college_options"] = [
        {
            "name": item["name"],
            "kind": COLLEGE_KIND_LABELS.get((item["ownership"], item["kind"]), "Private college or university"),
            "id": item.get("id", ""),
            "city": item["city"],
            "url": item["url"],
            "net_price": item["net_price"],
            "graduation_rate": item["graduation_rate"],
            "why": item["why"],
        }
        for item in picks["colleges"]
    ]


COURSE_KIND_LABELS = {
    "AP": "AP",
    "Dual enrollment": "Dual enrollment",
    "Online": "Online (FLVS)",
    "Career & technical": "Career & technical (CTE)",
    "Core": "Core",
}


def _clean(raw: dict, resources: list[dict], found: dict | None = None) -> dict:
    content = dict(raw)
    by_id = {item["id"]: item for item in resources}

    if found is not None:
        _official_picks(content, found)

    # Model-written text: remove Markdown markers and made-up field names.
    for key in ("headline", "where_you_are", "first_step"):
        content[key] = text_clean.clean_paragraph(content.get(key, ""))

    for section in ("what_to_learn", "high_school_courses", "college_majors", "certifications", "online_learning", "college_options", "picked_resources"):
        items = []

        for item in content.get(section, []):
            item = {
                field: (text_clean.clean_paragraph(value) if field in PROSE_FIELDS else value)
                for field, value in item.items()
            }

            if not any(item.get(field) for field in PROSE_FIELDS if field in item):
                continue

            items.append(item)

        content[section] = items

    raw_ladder = content.get("ladder") or {}
    ladder = []

    for key, horizon in HORIZON_KEYS.items():
        rung = raw_ladder.get(key)

        if not rung:
            continue

        steps = text_clean.clean_items(rung.get("steps", []), 4)
        goal = text_clean.clean_paragraph(rung.get("goal", ""))

        if goal or steps:
            ladder.append({"horizon": horizon, "goal": goal, "steps": steps})

    content["ladder"] = ladder

    for item in content.get("online_learning", []):
        template = SEARCH_URLS.get(item["provider"])
        item["url"] = template.format(quote_plus(item["search"] or item["topic"])) if template else ""

    picked = []
    picked_ids: set[str] = set()

    for item in content.get("picked_resources", []):
        if item["id"] in by_id and item["id"] not in picked_ids:
            picked_ids.add(item["id"])
            picked.append(item)

    content["picked_resources"] = picked

    return content


def _to_dict(career: dict, record: CareerRoadmap | None) -> dict:
    return {
        "slug": career["slug"],
        "title": career["title"],
        "resources": curated_resources(career["family"]),
        "roadmap": record.content if record else None,
        "generated_at": record.updated_at.isoformat() if record and record.updated_at else None,
        "timeline_id": record.timeline_id if record else None,
    }


def _career_or_404(slug: str) -> dict:
    career = career_catalog.get_career(slug)

    if career is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    return career


async def _record(db, student_id: str, slug: str) -> CareerRoadmap | None:
    return (
        await db.execute(
            select(CareerRoadmap).where(
                CareerRoadmap.student_id == student_id,
                CareerRoadmap.career_slug == slug,
            )
        )
    ).scalar_one_or_none()


async def get_roadmap(student_id: str, slug: str) -> dict:
    career = _career_or_404(slug)

    async with AsyncSessionLocal() as db:
        record = await _record(db, student_id, slug)

        # Forget a progress link whose timeline the student deleted.
        if record and record.timeline_id is not None:
            timeline = await db.get(ProgressTimeline, record.timeline_id)

            if timeline is None or timeline.student_id != student_id:
                record.timeline_id = None
                await db.commit()

    return await _with_living(student_id, career, record)


async def generate_roadmap(student_id: str, slug: str) -> dict:
    career = _career_or_404(slug)
    resources = curated_resources(career["family"])
    context = await build_context(student_id, None, career["title"])
    found = await pathways.candidates(slug)

    raw = await background_json(
        [
            {
                "role": "system",
                "content": (
                    ROADMAP_PROMPT
                    + "\n\n## Grade stage\n"
                    + plan_stages.stage_text(context["profile"].get("grade_level", ""))
                    + "\n\n"
                    + context_block(context)
                    + "\n\n## Resources you may pick from (id: title)\n"
                    + _resource_list(resources)
                    + "\n\n"
                    + pathways.candidates_text(found)
                ),
            },
            {"role": "user", "content": _career_facts(career)},
        ],
        schema=_schema([item["id"] for item in resources], found),
        schema_name="career_roadmap",
        max_tokens=4500,
        temperature=0.4,
    )

    content = _clean(text_clean.scrub_foreign(raw), resources, found)

    async with AsyncSessionLocal() as db:
        record = await _record(db, student_id, slug)

        if record is None:
            record = CareerRoadmap(student_id=student_id, career_slug=slug, content=content)
            db.add(record)
        else:
            record.content = merge_progress(record.content, content)
            record.updated_at = datetime.utcnow()

        await db.commit()
        await db.refresh(record)

    return await _with_living(student_id, career, record)


async def track_roadmap(student_id: str, slug: str) -> dict:
    """Turn the roadmap's near-term steps into a My Progress timeline."""

    current = await get_roadmap(student_id, slug)

    if current["roadmap"] is None:
        raise HTTPException(status_code=409, detail="Create your roadmap first.")

    if current["timeline_id"] is not None:
        return current

    roadmap = current["roadmap"]

    timeline = await create_progress_timeline(
        student_id,
        ProgressTimelineCreate(
            title=f"Roadmap: {current['title']}"[:255],
            description=roadmap.get("headline", ""),
            status="in_progress",
        ),
    )

    order = 0

    for rung in roadmap.get("ladder", []):
        if rung["horizon"] not in TRACKED_HORIZONS:
            continue

        for step in rung["steps"]:
            await create_progress_task(
                student_id,
                timeline["id"],
                ProgressTaskCreate(
                    title=step[:255],
                    notes=f"{rung['horizon']}: {rung['goal']}",
                    priority="high" if rung["horizon"] == HORIZONS[0] else "medium",
                    sort_order=order,
                ),
            )
            order += 1

    async with AsyncSessionLocal() as db:
        record = await _record(db, student_id, slug)
        record.timeline_id = timeline["id"]
        await db.commit()

    return {**current, "timeline_id": timeline["id"]}


async def list_roadmaps(student_id: str, limit: int = 6) -> list[dict]:
    async with AsyncSessionLocal() as db:
        records = (
            await db.execute(
                select(CareerRoadmap)
                .where(CareerRoadmap.student_id == student_id)
                .order_by(CareerRoadmap.updated_at.desc())
                .limit(limit)
            )
        ).scalars().all()

    roadmaps = []

    for record in records:
        career = career_catalog.get_career(record.career_slug)

        if career is None:
            continue

        roadmaps.append(
            {
                "slug": career["slug"],
                "title": career["title"],
                "family": career["family"],
                "headline": record.content.get("headline", ""),
                "first_step": record.content.get("first_step", ""),
                "tracked": record.timeline_id is not None,
                "updated_at": record.updated_at.isoformat() if record.updated_at else None,
            }
        )

    return roadmaps


# ---------------------------------------------------------------------------
# Living roadmap: "you are here", Next Step shaped steps, progress that survives a
# refresh, sourced dates, and "updated since you made this".
# ---------------------------------------------------------------------------

RESOURCES_FILE = "backend/app/data/career_resources.json"
DEADLINES_FILE = "backend/app/data/deadlines.json"
HORIZON_MINUTES = {"next_2_weeks": 15, "this_semester": 20, "this_school_year": 30}  # later horizons are plans, not tasks
HORIZON_DAYS = [("next_2_weeks", 14), ("this_semester", 120), ("this_school_year", 365)]
DATE_IN_TEXT = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
)


def step_key(text: str) -> str:
    """A stable id for a step: the same words give the same key, so progress finds it again."""

    return hashlib.sha1(" ".join(text.lower().split()).encode(), usedforsecurity=False).hexdigest()[:10]


def drop_unsourced_dates(steps: list[str], sourced_dates: set[str]) -> list[str]:
    """A step that names a date no sourced deadline backs is dropped, never shown as fact."""

    return [step for step in steps if all(found in sourced_dates for found in DATE_IN_TEXT.findall(step))]


def _roadmap_step(slug: str, horizon_key: str, goal: str, text: str, done: bool, today: date | None = None) -> dict:
    title = next_step_service._words(text)
    minutes = HORIZON_MINUTES.get(horizon_key)
    how = [f"Set aside about {minutes} minutes.", f"Do this one thing: {title}", "Come back and check it off."] if minutes else []

    return {
        "id": f"rm:{slug}:{step_key(text)}",
        "key": step_key(text),
        "kind": "roadmap",
        "title": title,
        "why": goal or "It moves you toward this career.",
        "how": how,
        "minutes": minutes,
        "done_when": f"You've done it: {title}." if minutes else "You know what this stage asks of you.",
        "href": "",
        "cta": "Mark done" if minutes else "",
        "due_date": None,
        "source": None,
        "done": done,
        "past": stale_dates.is_past(text, today or date.today()),  # flagged, never deleted: the student's history stays
    }


def horizon_dates(deadlines: list[dict], grade: int | None, today: date) -> dict[str, list[dict]]:
    """Dates per horizon, only from sourced deadlines that apply to the student's grade."""

    out: dict[str, list[dict]] = {}

    for entry in deadlines:
        if grade is None or grade not in entry.get("grades", []):
            continue

        try:
            days = (date.fromisoformat(entry["date"]) - today).days
        except (KeyError, ValueError):
            continue

        for key, limit in HORIZON_DAYS:
            if 0 <= days <= limit:
                out.setdefault(key, []).append({"title": entry["title"], "date": entry["date"], "source": entry["source"], "url": entry["url"], "as_of": entry["as_of"]})
                break

    return out


def build_path(slug: str, content: dict, dates: dict[str, list[dict]] | None = None, sourced_dates: set[str] | None = None) -> list[dict]:
    """The six horizons with Next Step shaped steps and the student's checked-off progress."""

    done = (content or {}).get("done_steps") or {}
    by_label = {rung["horizon"]: rung for rung in (content or {}).get("ladder", [])}
    sourced = sourced_dates if sourced_dates is not None else set()
    path = []

    for key, label in HORIZON_KEYS.items():
        rung = by_label.get(label)
        texts = drop_unsourced_dates(rung["steps"], sourced) if rung else []
        steps = [_roadmap_step(slug, key, rung["goal"], text, step_key(text) in done) for text in texts]
        path.append({"key": key, "horizon": label, "goal": rung["goal"] if rung else "", "steps": steps, "dates": (dates or {}).get(key, []), "current": False})

    here = you_are_here(path)

    if here is not None:
        path[here]["current"] = True

    return path


def you_are_here(path: list[dict]) -> int | None:
    """The first horizon with a step still to do; when everything is done, the last horizon with steps."""

    with_steps = [i for i, horizon in enumerate(path) if horizon["steps"]]

    for i in with_steps:
        if any(not step["done"] for step in path[i]["steps"]):
            return i

    return with_steps[-1] if with_steps else None


def merge_progress(old: dict | None, new: dict) -> dict:
    """A fresh roadmap never un-checks what the student did: checked steps carry over, and a
    checked step the new text dropped is kept in its horizon, still checked."""

    done = dict((old or {}).get("done_steps") or {})
    merged = {**new, "done_steps": done}

    if not done:
        return merged

    ladder = [dict(rung, steps=list(rung["steps"])) for rung in merged.get("ladder", [])]
    labels = {rung["horizon"]: rung for rung in ladder}

    for key, info in done.items():
        rung = labels.get(info.get("horizon"))

        if rung is None:
            rung = {"horizon": info.get("horizon", HORIZONS[0]), "goal": "", "steps": []}
            ladder.append(rung)
            labels[rung["horizon"]] = rung

        if all(step_key(step) != key for step in rung["steps"]):
            rung["steps"].append(info["text"])

    order = {label: i for i, label in enumerate(HORIZONS)}
    merged["ladder"] = sorted(ladder, key=lambda rung: order.get(rung["horizon"], 99))

    return merged


def _sourced(entry: dict) -> bool:
    """A link or source a student sees must carry source, url and as_of (same rule as update_queue.validate)."""

    return all(entry.get(field) for field in ("source", "url", "as_of"))


def apply_updates(resources: list[dict], approved: list[dict]) -> list[dict]:
    """Approved updates only: a broken link is hidden, a changed one takes its approved fields."""

    hidden = {u["target_id"] for u in approved if u["data_file"] == RESOURCES_FILE and u["change"] == "broken"}
    patches = {
        u["target_id"]: u["entry"]
        for u in approved
        if u["data_file"] == RESOURCES_FILE
        and u.get("entry")
        and (u["change"] == "update" or (u["change"] == "changed" and _sourced(u["entry"])))
    }
    out = []

    for item in resources:
        if item["id"] in hidden:
            continue

        patch = {k: v for k, v in (patches.get(item["id"]) or {}).items() if k in ("url", "title", "description", "as_of", "source")}
        out.append({**item, **patch})

    return out


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _since(record) -> datetime | None:
    seen = (record.content or {}).get("seen_updates_at")

    return max(filter(None, [_aware(record.updated_at), _aware(datetime.fromisoformat(seen)) if seen else None]), default=None)


def whats_new(approved: list[dict], picked_ids: set[str], titles: dict[str, str]) -> list[dict]:
    """Approved updates that touch this roadmap: a resource it shows, or any deadline."""

    news = []

    for u in approved:
        if u["data_file"] == RESOURCES_FILE and u["target_id"] in picked_ids:
            what = {"broken": "A link stopped working, so it was hidden.", "changed": "This link or page changed.", "update": "This was updated."}.get(u["change"], "This was updated.")
            news.append({"kind": "resource", "id": u["target_id"], "title": titles.get(u["target_id"], u["target_id"]), "what": what})
        elif u["data_file"] == DEADLINES_FILE:
            news.append({"kind": "deadline", "id": u["target_id"], "title": (u.get("entry") or {}).get("title", u["target_id"]), "what": "A deadline was added or changed."})

    return news


def cost_notes(college_options: list[dict]) -> list[dict]:
    """Cost lines straight from the college cost service; a college it doesn't know gets none."""

    notes = []

    for college in college_options:
        try:
            found = college_cost_service.estimate(college.get("id", ""), {}) if college.get("id") else None
        except Exception:  # missing data must never break the roadmap
            found = None

        if found:
            notes.append({"id": found["id"], "name": found["name"], "yearly_cost": found["yearly_cost"], "scholarships": found["scholarships"]["may_qualify"], "note": found["cost_after_scholarships_note"]})

    return notes


async def _grade(student_id: str) -> int | None:
    from app.services import student_service

    return next_step_service.grade_number((await student_service.get_profile_dict(student_id)).get("grade_level", ""))


async def _approved_deadlines() -> list[dict]:
    """Deadlines the person approved from the queue; the same source rules apply."""

    rows = await update_queue.approved_since(None, DEADLINES_FILE)

    return [{"id": u["target_id"], **u["entry"]} for u in rows if u["change"] in ("add", "update") and all((u.get("entry") or {}).get(f) for f in next_step_service.DEADLINE_FIELDS if f != "id")]


async def _with_living(student_id: str, career: dict, record: CareerRoadmap | None) -> dict:
    base = _to_dict(career, record)
    approved = await update_queue.approved_since(None, RESOURCES_FILE)
    base["resources"] = apply_updates(base["resources"], approved)
    valid = {item["id"] for item in base["resources"]}

    if record is None:
        return {**base, "path": [], "you_are_here": None, "updates": [], "cost_notes": []}

    content = dict(record.content)
    content["picked_resources"] = [item for item in content.get("picked_resources", []) if item["id"] in valid]
    base["roadmap"] = content
    deadlines = next_step_service.load_deadlines() + await _approved_deadlines()
    dates = horizon_dates(deadlines, await _grade(student_id), date.today())
    path = build_path(career["slug"], content, dates, {entry["date"] for entry in deadlines})
    since = _since(record)
    fresh = [u for u in await update_queue.approved_since(since) if u["data_file"] in (RESOURCES_FILE, DEADLINES_FILE)]
    titles = {item["id"]: item["title"] for item in base["resources"]}

    return {
        **base,
        "path": path,
        "you_are_here": next((h["key"] for h in path if h["current"]), None),
        "updates": whats_new(fresh, {item["id"] for item in content.get("picked_resources", [])}, titles),
        "cost_notes": cost_notes(content.get("college_options", [])),
    }


async def set_step_done(student_id: str, slug: str, key: str, done: bool) -> dict:
    career = _career_or_404(slug)

    async with AsyncSessionLocal() as db:
        record = await _record(db, student_id, slug)

        if record is None:
            raise HTTPException(status_code=404, detail="Create your roadmap first.")

        found = None

        for rung in record.content.get("ladder", []):
            for text in rung["steps"]:
                if step_key(text) == key:
                    found = (rung["horizon"], text)

        if found is None:
            raise HTTPException(status_code=404, detail="Step not found.")

        content = dict(record.content)
        marks = dict(content.get("done_steps") or {})

        if done:
            marks[key] = {"text": found[1], "horizon": found[0], "at": datetime.now(timezone.utc).isoformat()}
        else:
            marks.pop(key, None)

        content["done_steps"] = marks
        record.content = content
        await db.commit()
        await db.refresh(record)

    return await _with_living(student_id, career, record)


async def refresh_roadmap(student_id: str, slug: str) -> dict:
    """One tap: take in approved updates (links, dates, costs) without touching the steps or
    what the student checked off. No model call."""

    career = _career_or_404(slug)

    async with AsyncSessionLocal() as db:
        record = await _record(db, student_id, slug)

        if record is None:
            raise HTTPException(status_code=404, detail="Create your roadmap first.")

        content = dict(record.content)
        content["seen_updates_at"] = datetime.now(timezone.utc).isoformat()
        record.content = content
        await db.commit()
        await db.refresh(record)

    return await _with_living(student_id, career, record)
