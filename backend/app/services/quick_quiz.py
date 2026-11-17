"""
The 2-minute quick quiz: this-or-that taps, then 3 catalog careers with reasons built in code.

Why it exists: an undecided student should get something useful in about two minutes, before
any transcript or the long interest quiz. No model is involved. Every option maps to RIASEC
types and school subjects, every match comes from the career catalog, and every reason cites
only signals that really map to that career (its interest types or its subject list).

Signals come in three kinds: quick-quiz answers, the student's own profile entries, and facts
they confirmed (a suggested fact never counts). The quick quiz never writes `interest_scores`,
so the full quiz still counts as not done; it only seeds that quiz. Answers and matches are kept
in the student's own profile record under `quick_quiz`.
"""

from datetime import datetime, timezone

from fastapi import HTTPException

from app.services import career_catalog, career_fit_service, tracks

MAX_PICKS = 3
MAX_PHRASE = 60
SEED_RATING = 4  # "Like" on the full quiz's 1-5 scale
SEED_MAX_SUBJECTS = 4

NOTE = "These are ideas to check, not a test result. Open each career page to see the pay, the training and what a normal day looks like."

R, I, A, S, E, C = "Realistic", "Investigative", "Artistic", "Social", "Enterprising", "Conventional"

# (question id, prompt, (option id, label, types, subjects), (option id, label, types, subjects))
QUESTIONS: list[dict] = [
    {"id": "q1", "prompt": "Which sounds more fun?", "options": [
        {"id": "a", "label": "Build or fix something with your hands", "types": [R], "subjects": ["Technical Education"]},
        {"id": "b", "label": "Work out why something happens", "types": [I], "subjects": ["Physics"]}]},
    {"id": "q2", "prompt": "Which would you rather do?", "options": [
        {"id": "a", "label": "Design a poster or edit a video", "types": [A], "subjects": ["Art & Design"]},
        {"id": "b", "label": "Help someone learn a new skill", "types": [S], "subjects": ["Education"]}]},
    {"id": "q3", "prompt": "On a group project, you would rather", "options": [
        {"id": "a", "label": "Lead the team and make the plan", "types": [E], "subjects": ["Business"]},
        {"id": "b", "label": "Keep everything organized and on track", "types": [C], "subjects": ["Math"]}]},
    {"id": "q4", "prompt": "Which sounds better?", "options": [
        {"id": "a", "label": "Write a story or news article", "types": [A], "subjects": ["English", "Journalism & Media"]},
        {"id": "b", "label": "Run an experiment in a lab", "types": [I], "subjects": ["Chemistry", "Biology"]}]},
    {"id": "q5", "prompt": "Which would you pick?", "options": [
        {"id": "a", "label": "Care for patients or animals", "types": [S], "subjects": ["Health Science", "Biology"]},
        {"id": "b", "label": "Work outdoors with plants or machines", "types": [R], "subjects": ["Agriculture"]}]},
    {"id": "q6", "prompt": "Which sounds more like you?", "options": [
        {"id": "a", "label": "Pitch an idea to win people over", "types": [E], "subjects": ["Business", "Government & Civics"]},
        {"id": "b", "label": "Study numbers to find a pattern", "types": [I, C], "subjects": ["Math", "Economics"]}]},
    {"id": "q7", "prompt": "Which would you rather try?", "options": [
        {"id": "a", "label": "Coach or tutor younger kids", "types": [S], "subjects": ["Education", "Psychology"]},
        {"id": "b", "label": "Write code or build an app", "types": [I], "subjects": ["Computer Science"]}]},
    {"id": "q8", "prompt": "Which sounds more fun?", "options": [
        {"id": "a", "label": "Perform or make music", "types": [A], "subjects": ["Art & Music"]},
        {"id": "b", "label": "Plan a budget for a club", "types": [C], "subjects": ["Economics"]}]},
    {"id": "q9", "prompt": "Which would you rather do?", "options": [
        {"id": "a", "label": "Debate a big question", "types": [E], "subjects": ["Government & Civics", "History"]},
        {"id": "b", "label": "Help a friend through a hard time", "types": [S], "subjects": ["Psychology"]}]},
    {"id": "q10", "prompt": "Which project sounds better?", "options": [
        {"id": "a", "label": "Design a bridge or a machine", "types": [R, I], "subjects": ["Engineering & Technology"]},
        {"id": "b", "label": "Make something people want to buy", "types": [E, A], "subjects": ["Business", "Art & Design"]}]},
]

_BY_ID = {question["id"]: question for question in QUESTIONS}
_KIND_ORDER = {"quick_quiz": 0, "profile": 1, "fact": 2}
_PROFILE_KEYS = ("favorite_subjects", "interests", "hobbies", "activities", "strengths")
_FACT_CATEGORIES = career_fit_service.TOLD_CATEGORIES


def public_questions() -> list[dict]:
    """What the page needs: ids and labels only (the mapping stays in code)."""

    return [
        {"id": q["id"], "prompt": q["prompt"], "options": [{"id": o["id"], "label": o["label"]} for o in q["options"]]}
        for q in QUESTIONS
    ]


def validate(answers: dict, auto: list | None = None) -> tuple[dict[str, str], list[str]]:
    """Unknown question or option ids are a 400. Returns clean answers and the ids the student let us pick."""

    if not isinstance(answers, dict):
        raise HTTPException(status_code=400, detail="Those answers didn't look right. Please try again.")

    clean: dict[str, str] = {}

    for question_id, option_id in answers.items():
        question = _BY_ID.get(question_id)

        if question is None or option_id not in {o["id"] for o in question["options"]}:
            raise HTTPException(status_code=400, detail="One of those answers isn't on the quiz. Please try again.")

        clean[question_id] = option_id

    picked = [qid for qid in dict.fromkeys(auto or []) if qid in clean]

    return clean, picked


def _option(question_id: str, option_id: str) -> dict:
    return next(o for o in _BY_ID[question_id]["options"] if o["id"] == option_id)


def _phrase_signal(kind: str, phrase: str) -> dict | None:
    text = " ".join(str(phrase or "").split())[:MAX_PHRASE]

    if not text:
        return None

    types = sorted(career_fit_service._interests_in(text))
    subjects = sorted(career_fit_service._subjects_in(text))

    if not types and not subjects:
        return None

    return {"kind": kind, "label": text, "types": types, "subjects": subjects}


def build_signals(answers: dict[str, str], auto: list[str], profile: dict, facts: list[dict]) -> list[dict]:
    """
    Every signal that can back a reason. A tap the student let us pick ("Pick for me") still
    shapes the ranking but is never cited as something they chose.
    """

    signals = []

    for question_id, option_id in answers.items():
        option = _option(question_id, option_id)
        signals.append({"kind": "quick_quiz", "label": option["label"], "types": list(option["types"]), "subjects": list(option["subjects"]), "citable": question_id not in auto})

    seen: set[str] = set()

    for key in _PROFILE_KEYS:
        for phrase in profile.get(key) or []:
            signal = _phrase_signal("profile", phrase)

            if signal and signal["label"].lower() not in seen:
                seen.add(signal["label"].lower())
                signals.append({**signal, "citable": True})

    for fact in facts:  # confirmed only: a suggested fact is not something the student said
        if fact.get("status") != "confirmed" or fact.get("category") not in _FACT_CATEGORIES:
            continue

        signal = _phrase_signal("fact", fact.get("value"))

        if signal and signal["label"].lower() not in seen:
            seen.add(signal["label"].lower())
            signals.append({**signal, "citable": True})

    return signals


def _links(career: dict, signal: dict) -> list[str]:
    """Why this signal maps to this career: its interest types (top 3) or its subject list. Empty means it doesn't."""

    links = []

    for index, kind in enumerate(career["interests"][:2]):
        if kind in signal["types"]:
            links.append((index, f"it fits {career['interest_labels'][index].lower()}"))
            break

    for subject in career["subjects"]:
        if subject in signal["subjects"]:
            links.append((3, f"this job uses {subject}"))
            break

    return [text for _, text in sorted(links)]


def _weight(career: dict, signal: dict) -> float:
    best = 0.0

    for index, kind in enumerate(career["interests"][:2]):
        if kind in signal["types"]:
            best = max(best, (1.0, 0.7)[index])

    for index, subject in enumerate(career["subjects"][:4]):
        if subject in signal["subjects"]:
            best = max(best, 0.9 - 0.1 * index)

    return best


def _fragment(signal: dict) -> str:
    if signal["kind"] == "quick_quiz":
        return f"you chose “{signal['label']}”"

    if signal["kind"] == "fact":
        return f"you confirmed “{signal['label']}”"

    return f"you listed “{signal['label']}” in your profile"


def _pick_signals(support: list[tuple[int, dict]], used: dict[int, int]) -> list[tuple[int, dict]]:
    """Up to 3 citable signals, as many kinds as there are, the least-used first (so one signal doesn't lead every reason)."""

    citable = [(i, s) for i, s in support if s["citable"]]
    chosen: list[tuple[int, dict]] = []

    for kind in _KIND_ORDER:
        of_kind = sorted((pair for pair in citable if pair[1]["kind"] == kind), key=lambda pair: (used.get(pair[0], 0), pair[0]))

        if of_kind:
            chosen.append(of_kind[0])

    if len(chosen) < 2:  # one kind only: two different signals of it
        rest = sorted((pair for pair in citable if pair not in chosen), key=lambda pair: (used.get(pair[0], 0), pair[0]))
        chosen += rest[: 2 - len(chosen)]

    chosen.sort(key=lambda pair: (used.get(pair[0], 0), _KIND_ORDER[pair[1]["kind"]], pair[0]))

    return chosen[:MAX_PICKS]


def _fill_from_track(matches: list[dict], track: dict) -> tuple[list[dict], bool]:
    """
    Up to 3 matches: when fewer have a quiz-based reason, the track's approved leads_to careers fill
    in with a code-built, cited reason. Never from outside the track. `fewer` only when leads_to
    itself has fewer than 3 careers.
    """

    name = (tracks.get(track["track"]) or {}).get("name", "")
    have = {match["slug"] for match in matches}
    by_slug = {career["slug"]: career for career in career_catalog.load_catalog()["careers"] if not career.get("variant_of")}

    for slug in (tracks.get(track["track"]) or {}).get("leads_to") or []:
        if len(matches) >= MAX_PICKS:
            break

        career = by_slug.get(slug)

        if career and slug not in have:
            have.add(slug)
            text = f"{career['title']}: one of the careers the {name} track leads to ({tracks.citation_text()})."
            matches.append({
                "slug": slug,
                "title": career["title"],
                "reasons": [{"text": text, "signals": [{"kind": "track", "label": name}], "citation": tracks.citation()}],
                "from_track": True,
            })

    return matches, len(matches) < MAX_PICKS


def build_result(signals: list[dict], *, now: datetime | None = None, track: dict | None = None) -> dict:
    """Exactly 3 different catalog careers, each with one code-built reason. Raises 400 if there isn't enough to go on."""

    scored = []
    leads = tracks.leads_to(track)
    bridges = tracks.bridges(track)

    for career in career_catalog.load_catalog()["careers"]:
        if career.get("variant_of"):
            continue  # title pages share their occupation's page; keep matches different

        # A tracked student's matches come from careers their track leads to; others only with a sourced bridge note.
        if leads is not None and career["slug"] not in leads and career["slug"] not in bridges:
            continue

        support = [(i, s) for i, s in enumerate(signals) if _links(career, s)]
        citable = [pair for pair in support if pair[1]["citable"]]

        if not citable:
            continue

        kinds = {s["kind"] for _, s in citable}
        score = sum(_weight(career, s) for _, s in support) + 1.5 * (len(kinds) - 1)
        scored.append((score, career, support))

    # A tracked student is never turned away over thin data: the track's own careers fill the rest (below).
    if len(scored) < MAX_PICKS and leads is None:
        raise HTTPException(status_code=400, detail="I need a few more answers to find careers. Try answering a couple more.")

    used: dict[int, int] = {}
    lead_used: dict[int, int] = {}
    matches = []
    remaining = scored

    for _ in range(min(MAX_PICKS, len(scored))):
        def effective(item):
            score, career, support = item
            lead = _pick_signals(support, used)[0][0]

            return (-(score - 1.2 * lead_used.get(lead, 0)), career["title"])

        score, career, support = min(remaining, key=effective)
        remaining = [item for item in remaining if item[1]["slug"] != career["slug"]]
        picks = _pick_signals(support, used)
        lead_used[picks[0][0]] = lead_used.get(picks[0][0], 0) + 1

        for index, _ in picks:
            used[index] = used.get(index, 0) + 1

        parts = [f"{_fragment(signal)} ({'; '.join(_links(career, signal))})" for _, signal in picks]
        text = f"{career['title']}: " + ", and ".join(parts) + "."

        match = {
            "slug": career["slug"],
            "title": career["title"],
            "reasons": [{"text": text, "signals": [{"kind": signal["kind"], "label": signal["label"]} for _, signal in picks]}],
        }

        if leads is not None and career["slug"] not in leads:
            match["bridge"] = bridges[career["slug"]]

        matches.append(match)

    fewer = False

    if leads is not None and len(matches) < MAX_PICKS:
        matches, fewer = _fill_from_track(matches, track)

    return {
        **({"fewer_matches": True} if fewer else {}),
        "matches": matches,
        "note": NOTE,
        "links": [{"slug": m["slug"], "title": m["title"], "href": f"/explore/{m['slug']}"} for m in matches],
        "taken_at": (now or datetime.now(timezone.utc)).isoformat(),
    }


async def load(student_id: str) -> dict | None:
    from app.services.student_service import get_profile_dict

    return (await get_profile_dict(student_id)).get("quick_quiz")


async def submit(student_id: str, answers: dict, auto: list | None = None) -> dict:
    """Score and save this student's answers and matches. Never touches interest_scores."""

    from app.services.student_service import get_profile_dict, list_facts, save_profile_dict

    clean, picked = validate(answers, auto)
    profile = await get_profile_dict(student_id)
    signals = build_signals(clean, picked, profile, await list_facts(student_id))
    result = build_result(signals, track=tracks.scope(profile))
    await save_profile_dict(student_id, {"quick_quiz": {"answers": clean, "auto": picked, "result": result}})

    return result


def seed(profile: dict) -> dict | None:
    """Pre-fills for the full quiz from the quick answers: types the student leaned toward and subjects they picked. Editable there."""

    stored = (profile.get("quick_quiz") or {}).get("answers")

    if not stored:
        return None

    from app.services import interest_quiz

    leaning: set[str] = set()
    subjects: dict[str, int] = {}

    for question_id, option_id in stored.items():
        if question_id not in _BY_ID:
            continue

        option = _option(question_id, option_id)
        leaning |= set(option["types"])

        for subject in option["subjects"]:
            subjects[subject] = subjects.get(subject, 0) + 1

    ordered = sorted(subjects, key=lambda subject: (-subjects[subject], subject))[:SEED_MAX_SUBJECTS]

    return {
        "activities": {qid: SEED_RATING for qid, kind, _ in interest_quiz.ACTIVITIES if kind in leaning},
        "subjects": [s for s in ordered if s in career_catalog.all_subjects()],
    }
