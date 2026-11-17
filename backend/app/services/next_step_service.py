"""
The Next Step engine: one clear, small step for the student, plus at most two alternatives.

Candidates come from setup the student has not finished, the plan's open tasks, sourced
deadlines (deadlines.json), grade-level milestones and service-hours progress. Each is scored
by urgency, importance, effort and recency. The same input always gives the same output, and
Home and the counselor both read it here, so chat and Home never disagree.

A step shows a due date only when a sourced deadline entry backs it; a task's own due date
is used to rank it but is never shown as a fact. Events store ids, kinds and times only.
"""

import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.services import stale_dates, text_clean, track_check, tracks

DEADLINES_PATH = Path(__file__).resolve().parents[1] / "data" / "deadlines.json"
DEADLINE_FIELDS = ("id", "title", "date", "grades", "source", "url", "as_of")

MAX_TITLE_WORDS = 12
MAX_HOW = 3
MAX_MINUTES = 30
DEADLINE_WINDOW_DAYS = 60
# How long a step stays away after the student acts on it.
QUIET = {"dismissed": timedelta(days=30), "snoozed": timedelta(days=3), "done": timedelta(days=30)}
SHOWN_EVERY = timedelta(hours=1)
FALLBACK_ID = "explore:careers"

# Priority weights; tune with real completion data.
W_IMPORTANCE, W_URGENCY, W_EASE, W_RECENCY = 4.0, 3.0, 1.0, 0.5

# Grade-level milestones carry no dates: a date would need a source.
MILESTONES = {
    9: ("g9-activity", "Pick one club or activity to try this term", "Starting early gives you more to show later.", ["Look at your school's club list", "Choose one that sounds fun", "Ask when it meets"], "You know when and where it meets.", "/explore"),
    10: ("g10-classes", "Look at your classes for next year", "Next year's classes shape your options for college.", ["Open your plan and find your classes", "Write down the one you're most curious about", "Note what it builds toward"], "You know what your classes build toward.", "/plan"),
    11: ("g11-colleges", "Make a short list of three colleges to compare", "Junior year is when a short list gets useful.", ["Open the colleges in your plan", "Pick three that fit your goals", "Save them to your plan"], "You have three colleges written down.", "/plan"),
    12: ("g12-checklist", "Write your senior-year to-do list", "Senior year moves fast, and a list keeps it calm.", ["List what you still need for each college", "Ask your counselor what's missing", "Put the list in your plan"], "Your to-do list is written down.", "/plan"),
}


def _words(title: str) -> str:
    """Titles are verb-first and short; a long task title is cut at a word boundary."""

    words = title.strip().rstrip(".!").split()
    return " ".join(words[:MAX_TITLE_WORDS])


def _step(id_, kind, title, why, how, minutes, done_when, href, cta, *, importance, urgency=0.0, recency=0.0, due_date=None, source=None):
    return {
        "id": id_,
        "kind": kind,
        "title": _words(title),
        "why": why.strip(),
        "how": [line.strip() for line in how[:MAX_HOW]],
        "minutes": max(1, min(int(minutes), MAX_MINUTES)),
        "done_when": done_when.strip(),
        "href": href,
        "cta": cta,
        "due_date": due_date,
        "source": source,
        "_importance": importance,
        "_urgency": urgency,
        "_recency": recency,
    }


def load_deadlines(path: Path | None = None, college_id: str | None = None) -> list[dict]:
    """
    The one deadlines.json schema (id, title, date, grades, source, url, as_of; college_id is
    optional). Only entries that carry all of those are ever used: nothing is written from
    memory. With college_id, only that college's entries; college_cost_service reads here too.
    """

    try:
        data = json.loads((path or DEADLINES_PATH).read_text())
    except (OSError, ValueError):
        return []

    good = []

    for entry in data if isinstance(data, list) else []:
        if not valid_deadline(entry):
            continue

        if college_id is not None and str(entry.get("college_id", "")) != str(college_id):
            continue

        good.append(entry)

    return good


def valid_deadline(entry) -> bool:
    """One deadline is usable only with a source, url, as_of, grades and a real date."""

    if not isinstance(entry, dict) or not all(entry.get(field) for field in DEADLINE_FIELDS):
        return False

    if not str(entry["url"]).startswith(("http://", "https://")) or not isinstance(entry["grades"], list):
        return False

    try:
        date.fromisoformat(entry["date"])
    except ValueError:
        return False

    return True


def grade_number(grade_level: str) -> int | None:
    match = re.search(r"\d{1,2}", grade_level or "")
    number = int(match.group()) if match else None

    return number if number and 1 <= number <= 12 else None


def _days_urgency(days: int) -> float:
    if days <= 7:
        return 1.0
    if days <= 30:
        return 0.7

    return 0.4


def deadline_candidates(deadlines: list[dict], grade: int | None, today: date) -> list[dict]:
    steps = []

    for entry in deadlines:
        if entry.get("college_id") or grade is None or grade not in entry["grades"]:  # a college's own dates live in the cost view
            continue

        days = (date.fromisoformat(entry["date"]) - today).days

        if days < 0 or days > DEADLINE_WINDOW_DAYS:
            continue

        steps.append(
            _step(
                f"deadline:{entry['id']}", "deadline", f"Get ready for {entry['title']}",
                f"It's due on {entry['date']} ({days} day{'s' if days != 1 else ''} away), from {entry['source']}.",
                ["Open the official page", "Read what you need to send", "Write down what's still missing"],
                15, "You know what you still need before the date.", entry["url"], "See the details",
                importance=0.7, urgency=_days_urgency(days), due_date=entry["date"],
                source={"name": entry["source"], "url": entry["url"], "as_of": entry["as_of"]},
            )
        )

    return steps


def is_undecided(profile: dict) -> bool:
    """Undecided = no confirmed career goal and no quiz result (the same words in chat-quality and discovery-first)."""

    return not str(profile.get("career_aspiration") or "").strip() and not profile.get("interest_scores")


# An undecided student sees discovery before the transcript (0.95); anyone with a goal or a quiz result keeps today's order.
UNDECIDED_QUIZ_IMPORTANCE = 0.97
# The 2-minute quick quiz comes first for an undecided student who hasn't taken it (discovery-first).
UNDECIDED_QUICK_QUIZ_IMPORTANCE = 0.99


def setup_candidates(profile: dict, record: dict, plan: dict | None, pending_facts: int) -> list[dict]:
    """Today's fixed Home ladder, as candidates: each is a step only while it's unfinished."""

    if not profile.get("onboarding_completed"):
        return [_step("setup:onboarding", "onboarding", "Tell us a little about you", "Five quick questions so your counselor can personalize everything. You can skip any of them.", ["Answer what you like", "Skip any question"], 5, "You've finished the questions.", "/welcome", "Get started", importance=1.0)]

    missing = {item["key"] for item in record.get("missing") or []}
    steps = []

    if is_undecided(profile) and not (profile.get("quick_quiz") or {}).get("result"):
        steps.append(_step("setup:quick_quiz", "quiz", "Find 3 careers in 2 minutes", "Tap through a few this-or-that choices and get three careers to check out. No grades needed.", ["Tap the one you like more", "Skip any you can't pick", "Open a career that looks good"], 2, "You've seen your 3 careers.", "/quick-quiz", "Start the quick quiz", importance=UNDECIDED_QUICK_QUIZ_IMPORTANCE))

    if "transcript" in missing:
        steps.append(_step("setup:transcript", "transcript", "Upload your transcript", "Your grades decide which majors, colleges and scholarships are realistic for you. A photo or PDF of your unofficial transcript works.", ["Take a photo or find the PDF", "Upload it in your profile"], 10, "Your transcript shows in your profile.", "/profile?tab=documents", "Add my transcript", importance=0.95))

    if "resume" in missing:
        steps.append(_step("setup:resume", "resume", "Add your resume, with everything you've done", "Clubs, sports, jobs, babysitting, volunteering with hours, projects, awards. It all counts, and it all shapes your advice.", ["List what you've done", "Add hours where you know them", "Upload it in your profile"], 20, "Your resume shows in your profile.", "/profile?tab=documents", "Add my resume", importance=0.9))

    if not profile.get("interest_scores") or not record.get("major_minor"):
        steps.append(_step("setup:quiz", "quiz", "Take the interest quiz to find your major and minor", "You'll get your interest type and a major and minor picked from your grades, resume and answers.", ["Answer about 8 minutes of questions", "Read your result"], 10, "You can see your major and minor.", "/discover", "Start the quiz", importance=UNDECIDED_QUIZ_IMPORTANCE if is_undecided(profile) else 0.85))

    if plan is None:
        steps.append(_step("setup:plan", "plan", "Build My Path", "Your major and minor, the classes to take next, colleges to aim for with scholarships, and three steps for this month.", ["Open Build My Path", "Answer a couple of questions"], 10, "You have a saved plan.", "/plan", "Build My Path", importance=0.8))
    elif plan["status"] != "saved":
        steps.append(_step("setup:save_plan", "save_plan", "Save your career plan", "Saving turns your milestones into steps you can check off.", ["Open your plan", "Press Save"], 5, "Your plan says saved.", f"/plan/{plan['id']}", "Open my plan", importance=0.7))

    if pending_facts:
        steps.append(_step("setup:review_facts", "review_facts", f"Check {pending_facts} thing{'s' if pending_facts != 1 else ''} your counselor noticed", "Confirm what's right so future advice fits you better.", ["Open your profile", "Confirm or fix each one"], 5, "Nothing is waiting for review.", "/profile#memory", "Review", importance=0.4))

    hours = record.get("service_hours")

    if "hours" in missing:
        steps.append(_step("setup:hours", "hours", "Add your service hours", "Bright Futures needs 75 to 100 hours.", ["Add the places you volunteered", "Add the hours for each"], 10, "Your hours show in your profile.", "/profile", "Add my hours", importance=0.4))
    elif isinstance(hours, int) and hours < 75:
        steps.append(_step("hours:progress", "hours", f"Find your next service hours ({hours} so far)", "Bright Futures needs 75 to 100 hours, and every hour you add counts.", ["Think of one place you could help", "Ask when they need people", "Add the hours once you've done them"], 20, "You've picked where your next hours will come from.", "/explore", "Find a place", importance=0.35))

    return steps


def task_candidates(tasks: list[dict], plan: dict | None, today: date) -> list[dict]:
    """Open tasks from a saved plan. Their due dates rank them but are never shown."""

    if plan is None or plan["status"] != "saved":
        return []

    current = set(((plan.get("content") or {}).get("next_action_task_ids")) or [])
    steps = []

    for task in tasks[:10]:
        if stale_dates.is_past(task["title"], today):
            continue  # expired ("... in October" on Nov 12): it stays in the plan but is never today's step

        urgency = 0.0

        if task.get("due_date"):
            days = (task["due_date"] - today).days
            urgency = 0.5 * (1.0 if days <= 7 else 0.5 if days <= 30 else 0.0)

        soon = bool(task.get("due_date")) and (task["due_date"] - today).days <= 7
        recent = task.get("updated_at") and (today - task["updated_at"].date()).days <= 14
        steps.append(
            _step(f"task:{task['id']}", "task", task["title"], "Your plan says this is due soon. Check it off in the plan when it's done." if soon else "Your next step from your career plan. Check it off in the plan when it's done.", ["Open your plan", "Do this step", "Check it off"], 20, "You can check this step off in your plan.", f"/plan/{plan['id']}", "Open my plan", importance=0.65 if task["id"] in current else 0.6, urgency=urgency, recency=1.0 if recent else 0.0)
        )

    return steps


def milestone_candidates(grade: int | None, scope: dict | None = None) -> list[dict]:
    item = MILESTONES.get(grade or 0)

    if not item:
        return []

    key, title, why, how, done_when, href = item

    if key == "g10-classes" and scope is not None and scope.get("track"):
        # A tracked student's classes are set by their sheet: name them (never "ask your counselor").
        year_two = [entry["course"] for entry in tracks.classes({**scope, "year": 2}) if entry["year"] == 2]

        if year_two:
            why = f"Your Year 2 classes are {', '.join(year_two[:4])}."

    return [_step(f"milestone:{key}", "milestone", title, why, how, 15, done_when, href, "Let's go", importance=0.4)]


def fallback_step() -> dict:
    return _step(FALLBACK_ID, "explore", "Discover something new", "Browse careers and save the ones that spark your curiosity.", ["Open Explore", "Save one that interests you"], 10, "You've saved a career you like.", "/explore", "Explore careers", importance=0.05)


def score(step: dict) -> float:
    ease = 1.0 - step["minutes"] / MAX_MINUTES
    return W_IMPORTANCE * step["_importance"] + W_URGENCY * step["_urgency"] + W_EASE * ease + W_RECENCY * step["_recency"]


def quiet_ids(events: list[dict], now: datetime) -> set[str]:
    """Steps the student acted on recently: they don't come back for a set time."""

    hidden = set()

    for event in events:
        window = QUIET.get(event["kind"])

        if window and now - event["at"] < window:
            hidden.add(event["step_id"])

    return hidden


def public(step: dict) -> dict:
    shaped = {key: value for key, value in step.items() if not key.startswith("_")}
    shaped["description"] = shaped["why"]  # the Home card's older field name

    return shaped


AWAY_DAYS = 14
AWAY_MAX_MINUTES = 15


def rank(candidates: list[dict], hidden: set[str], away_days: int = 0) -> dict:
    """
    Exactly one primary and up to two alternatives. Ties break on id, so output is stable.
    A student back after two weeks or more gets small steps first (15 minutes or less) when any exist.
    """

    pool = {step["id"]: step for step in candidates if step["id"] not in hidden}

    if away_days >= AWAY_DAYS and any(step["minutes"] <= AWAY_MAX_MINUTES for step in pool.values()):
        pool = {key: step for key, step in pool.items() if step["minutes"] <= AWAY_MAX_MINUTES}

    ordered = sorted(pool.values(), key=lambda step: (-score(step), step["id"]))

    if not ordered:
        ordered = [fallback_step()]

    return {"primary": public(ordered[0]), "alternatives": [public(step) for step in ordered[1:3]]}


ASKS_NEXT = re.compile(r"\b(what (?:should|do|can) i (?:do|work on|start)(?: next| now| first)?|what(?:'s| is) (?:my )?next|next step|where (?:do|should) i (?:start|begin)|what now|what's next)\b", re.I)
# A step the reply already gives on its own: the footer would be a second one.
OWN_STEP = re.compile(r"\b(your next step|next step is|a good next step|the next step|start (?:by|with)|begin (?:by|with)|i(?:'d| would) (?:suggest|recommend)|i recommend|try (?:to|this)|here's (?:a|one) (?:small )?step)\b", re.I)
FOOTER = "Your next step:"


def asks_next_step(text: str) -> bool:
    return bool(ASKS_NEXT.search(text or ""))


def has_own_step(reply: str) -> bool:
    return bool(OWN_STEP.search(reply or ""))


def with_next_step_tail(reply: str, follow_up: str, step: dict | None, allow: str = "", user_text: str = "", track_scope: dict | None = None) -> str:
    """
    Chat's one next step is Home's step, as one footer, shown at most once. It is added only when
    the reply has no concrete step of its own, or when the student asked what to do next. It is
    never added twice (the reply is already streamed, so earlier text is never rewritten here). The title can come from stored plan or model text and is added after grounding
    and the script scrub, so it is scrubbed here (care turns, info requests and module turns never
    call this).
    """

    del follow_up  # kept for callers; a follow-up question no longer suppresses the step

    if step is None:
        return reply

    title = text_clean.clean_paragraph(text_clean.strip_foreign(str(step.get("title") or ""), allow)).strip().rstrip(".")

    if track_scope is not None:
        title = track_check.check_text(title, track_scope, add_line=False).strip().rstrip(".")

    if not title:
        return reply

    asked = asks_next_step(user_text)

    if not asked:
        if FOOTER.lower() in reply.lower() or has_own_step(reply):
            return reply  # already there (or the reply gives its own step): never a second footer

        return f"{reply.rstrip()}\n\n{FOOTER} {title}."

    # The student asked what's next: Home's step is the one step. A different step the reply
    # proposes is dropped whole (crisis sentences are never touched), then Home's is added once.
    from app.services import grounding

    def conflicting(sentence: str) -> str | None:
        named = OWN_STEP.search(sentence) or re.search(r"\bnext step\b", sentence, re.I)
        return None if named and title.lower() not in sentence.lower() else sentence

    reply = grounding.edit_sentences(reply, conflicting)
    reply = track_check.check_text(reply, track_scope) if track_scope is not None else reply

    if title.lower() in reply.lower():
        return reply

    return f"{reply.rstrip()}\n\n{FOOTER} {title}."


async def _load_events(student_id: str) -> list[dict]:
    since = datetime.now(timezone.utc) - timedelta(days=31)

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text("SELECT step_id, kind, created_at FROM next_step_events WHERE student_id = :s AND created_at >= :since"), {"s": student_id, "since": since})).all()

    return [{"step_id": row[0], "kind": row[1], "at": row[2]} for row in rows]


async def _add_event(student_id: str, step_id: str, kind: str) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(text("INSERT INTO next_step_events (student_id, step_id, kind) VALUES (:s, :step, :k)"), {"s": student_id, "step": step_id, "k": kind})
        await db.commit()


async def _open_tasks(student_id: str) -> list[dict]:
    from sqlalchemy import select

    from app.db.models import ProgressTask

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(
            select(ProgressTask).where(ProgressTask.student_id == student_id, ProgressTask.status != "done")
            .order_by(ProgressTask.due_date.is_(None), ProgressTask.due_date, ProgressTask.sort_order, ProgressTask.id)
        )).scalars().all()

    return [{"id": row.id, "title": row.title, "due_date": row.due_date if isinstance(row.due_date, date) else _as_date(row.due_date), "updated_at": row.updated_at} for row in rows]


def _as_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def saved_career_candidates(items: list[dict]) -> list[dict]:
    """Map career_fit_service's candidate dicts to the engine's shape. Their `due` is never shown: no source backs it."""

    steps = []

    for item in items:
        how = item.get("how") or ["Open the link or ask someone", "Write down one thing you noticed"]
        steps.append(
            _step(
                item["id"], "saved_career", item["title"], item["why"], how, item.get("minutes") or 10,
                item["done_when"], item.get("link") or f"/careers/{item.get('career_slug', '')}", "Do it",
                importance=float(item.get("importance", 0.3)),
            )
        )

    return steps


async def _saved_career_steps(student_id: str) -> list[dict]:
    from app.services import career_fit_service

    try:
        return saved_career_candidates(await career_fit_service.candidates_from_saved_careers(student_id, limit=3))
    except Exception:
        return []  # a hiccup here never takes the Next Step away


async def candidates_for(student_id: str, *, profile=None, record=None, plan=None, pending=None) -> list[dict]:
    """Every candidate for this student, built only from this student's records."""

    from app.services import student_record
    from app.services.plan_service import latest_plan
    from app.services.student_service import get_profile_dict, list_facts

    profile = profile if profile is not None else await get_profile_dict(student_id)
    record = record if record is not None else await student_record.build_record(student_id, profile)
    plan = plan if plan is not None else await latest_plan(student_id)

    if pending is None:
        pending = len([fact for fact in await list_facts(student_id) if fact["status"] == "suggested"])

    today = datetime.now(timezone.utc).date()
    grade = grade_number(profile.get("grade_level", ""))
    tasks = await _open_tasks(student_id)

    saved = await _saved_career_steps(student_id)

    try:
        chosen = await chosen_step(student_id)
    except Exception:
        chosen = None  # a hiccup here never takes the Next Step away

    return (
        ([chosen] if chosen else [])
        + setup_candidates(profile, record, plan, pending)
        + task_candidates(tasks, plan, today)
        + saved
        + deadline_candidates(load_deadlines(), grade, today)
        + milestone_candidates(grade, tracks.scope(profile))
    )


async def next_steps(student_id: str, *, record_shown: bool = True, **known) -> dict:
    now = datetime.now(timezone.utc)
    events = await _load_events(student_id)
    found = await candidates_for(student_id, **known)
    profile = known.get("profile")

    if profile is None and tracks.approved():
        from app.services.student_service import get_profile_dict

        profile = await get_profile_dict(student_id)

    scope = tracks.scope(profile) if profile is not None else None

    if scope is not None:
        # Class names and track talk in any step follow the student's sheet.
        found = [step for step in (track_check.clean_step(step, scope) for step in found) if step]

    result = rank(found, quiet_ids(events, now))

    if scope is not None:
        result["track"] = tracks.surface(profile)

    if record_shown:
        primary = result["primary"]["id"]
        recent = any(e["step_id"] == primary and e["kind"] == "shown" and now - e["at"] < SHOWN_EVERY for e in events)

        if not recent:
            await _add_event(student_id, primary, "shown")

    return result


async def counselor_step(student_id: str) -> dict | None:
    """The same primary step Home shows, for the end of a chat reply. Never raises."""

    try:
        return (await next_steps(student_id, record_shown=False))["primary"]
    except Exception:
        return None


async def act(student_id: str, step_id: str, kind: str) -> dict:
    """Record done, snoozed or dismissed. A step that isn't this student's raises LookupError."""

    if kind not in ("done", "snoozed", "dismissed"):
        raise ValueError(kind)

    ids = {step["id"] for step in await candidates_for(student_id)} | {FALLBACK_ID}

    if step_id not in ids:
        raise LookupError(step_id)

    if kind == "done" and step_id.startswith("task:"):
        from sqlalchemy import update

        from app.db.models import ProgressTask

        async with AsyncSessionLocal() as db:
            await db.execute(update(ProgressTask).where(ProgressTask.id == int(step_id[5:]), ProgressTask.student_id == student_id).values(status="done"))
            await db.commit()

    await _add_event(student_id, step_id, kind)

    return await next_steps(student_id)


# ---------------------------------------------------------------- chosen in chat

CHOSEN_PREFIX = "chat:"
CHOSEN_IMPORTANCE = 2.0  # a step the student chose themselves outranks every computed one


async def _owned_message(student_id: str, message_id: int):
    """The message only if it is this student's own assistant reply."""

    from app.db.models import Message

    async with AsyncSessionLocal() as db:
        message = await db.get(Message, message_id)

    if message is None or message.student_id != student_id or message.role != "assistant":
        return None

    return message


async def _chosen_messages(student_id: str, db=None) -> list:
    from sqlalchemy import select

    from app.db.models import Message

    query = select(Message).where(Message.student_id == student_id, Message.metadata_json.has_key("chosen")).order_by(Message.id.desc())

    if db is not None:
        return list((await db.execute(query)).scalars().all())

    async with AsyncSessionLocal() as session:
        return list((await session.execute(query)).scalars().all())


async def _set_chosen(student_id: str, message_id: int | None) -> None:
    """Exactly one chosen message per student (or none)."""

    from app.db.models import Message

    async with AsyncSessionLocal() as db:
        for message in await _chosen_messages(student_id, db):
            metadata = dict(message.metadata_json or {})
            metadata.pop("chosen", None)
            message.metadata_json = metadata

        if message_id is not None:
            target = await db.get(Message, message_id)

            if target is not None and target.student_id == student_id:
                target.metadata_json = {**(target.metadata_json or {}), "chosen": True}

        await db.commit()


def chosen_candidate(message) -> dict | None:
    """The step a confirm card carried, as an engine candidate with the id chat:<message_id>."""

    card = (message.metadata_json or {}).get("confirm_card") or {}
    step = card.get("step") or {}

    if card.get("kind") != "next_step" or not step.get("title"):
        return None

    return _step(
        f"{CHOSEN_PREFIX}{message.id}", "chosen", str(step["title"]), str(step.get("why") or "You picked this in chat."),
        [str(line) for line in (step.get("how") or [])] or ["Take the first small step", "Come back and check it off"],
        int(step.get("minutes") or 10), str(step.get("done_when") or "You've done it."), str(step.get("href") or "/explore"),
        str(step.get("cta") or "Let's go"), importance=CHOSEN_IMPORTANCE,
    )


async def chosen_step(student_id: str) -> dict | None:
    for message in await _chosen_messages(student_id):
        candidate = chosen_candidate(message)

        if candidate:
            return candidate

    return None


async def choose(student_id: str, message_id: int) -> dict:
    """Make the step on one of this student's replies their Home Next Step. Anyone else's message raises LookupError."""

    message = await _owned_message(student_id, message_id)

    if message is None or chosen_candidate(message) is None:
        raise LookupError(message_id)

    await _set_chosen(student_id, message_id)

    return await next_steps(student_id, record_shown=False)


async def unchoose(student_id: str) -> dict:
    await _set_chosen(student_id, None)

    return await next_steps(student_id, record_shown=False)
