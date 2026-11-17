"""
The AI Career Counselor: one bounded, observable turn at a time.

A turn is:
1. save the student's message
2. assemble context (profile, facts, documents, past conversations, plan)
3. stream a plain-text reply, then make one small structured call for what
   the app shows around it (quick replies, careers, facts, actions, title);
   or, when the student picked a deep-dive action, run the matching module
4. validate the output against the catalog and the student's own words
5. save the reply and propose facts for the student to confirm
6. summarize older turns in the background

The model never writes to the database directly; it can only propose.
"""

import asyncio
import json
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from collections.abc import AsyncIterator
from contextvars import ContextVar
from pathlib import Path

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.core.llm import BUSY_MESSAGE, LLMBusy, LLMError, background_completion, chat_json, chat_stream, llm_calls
from app.db.models import Conversation, Message, SavedCareer
from app.models.profile import StudentProfile
from app.services import agent, career_catalog, career_web_fallback, confirm_cards, escalation_service, career_expansion, college_match, info_needs, glossary_service, grounding, scholarship_answers, major_agent, next_step_service, plan_service, record_updates, records_invite, safety, scholarship_lookup, service_hours, student_record, text_clean, track_check, tracks, unstuck
from app.services.career_path_service import generate_career_path
from app.services.certification_service import generate_certification_guidance
from app.memory import service as memory_service
from app.services.context_service import build_context, context_block, grounding_corpus, recalled_corpus, target_majors
from app.services.conversation_service import (
    DEFAULT_TITLE,
    add_message,
    create_conversation,
    get_messages,
    get_owned_conversation,
    message_as_model_text,
    message_to_dict,
    remove_message,
    set_title_if_default,
)
from app.services.interview_service import generate_interview_prep
from app.services.project_service import generate_project_roadmap
from app.services.skill_gap_service import generate_skill_gap
from app.services.student_service import FACT_CATEGORIES, add_facts, get_profile_dict


logger = logging.getLogger("cie.counselor")

# The last turn's stage timings in this task; read by the latency benchmark.
last_turn_timing: ContextVar[dict | None] = ContextVar("last_turn_timing", default=None)


class _TurnTimer:
    """Wall time per stage of one turn, logged as one line (never content)."""

    def __init__(self) -> None:
        self.stages: dict[str, float] = {}
        self._start = self._mark = time.monotonic()
        self._token = llm_calls.set([])

    def lap(self, stage: str) -> None:
        now = time.monotonic()
        self.stages[stage] = round(now - self._mark, 3)
        self._mark = now

    def finish(self, kind: str, ok: bool) -> dict:
        calls = llm_calls.get() or []
        llm_calls.reset(self._token)

        record = {
            "kind": kind,
            "ok": ok,
            **self.stages,
            "total": round(time.monotonic() - self._start, 3),
            "llm_calls": len(calls),
            "prompt_tokens": sum(call["prompt_tokens"] for call in calls),
            "completion_tokens": sum(call["completion_tokens"] for call in calls),
        }

        logger.info("turn timing %s", " ".join(f"{key}={value}" for key, value in record.items()))
        last_turn_timing.set(record)

        return record


ACTIONS = [
    "build_plan",
    "explore_careers",
    "upload_document",
    "update_profile",
    "skill_check",
    "project_ideas",
    "certificates",
    "interview_practice",
    "career_roadmap",
]

MODULE_ACTIONS = {
    "skill_check": ("skill check", generate_skill_gap),
    "project_ideas": ("project idea", generate_project_roadmap),
    "certificates": ("certificates and courses guide", generate_certification_guidance),
    "interview_practice": ("interview practice set", generate_interview_prep),
    "career_roadmap": ("career roadmap", generate_career_path),
}


# Limits the validator enforces on every reply.
MAX_CAREER_SUGGESTIONS = 2
MAX_CARDS = 1  # chat-quality: one career or college card per reply
MAX_CHIPS = 3  # and three quick-reply chips
MAX_QUICK_REPLIES = 3
MAX_ACTIONS = 3

# Below this many known interests or subjects, ask before naming careers.
MIN_SIGNALS_FOR_CAREERS = 2

THIN_CONTEXT_NOTE = (
    "You know very little about this student's interests yet. Ask about them; "
    "don't name careers unless they asked about a specific one."
)

# Replies are kept short by the prompt, not by this limit: it only guards
# against a runaway reply. A reply that reaches it is continued, never cut
# (llm.chat_stream), and trimmed to a whole sentence as a last resort.
REPLY_MAX_TOKENS = 1200
EXTRAS_MAX_TOKENS = 250

# The second, structured call: what the app shows around the reply.
EXTRAS_SCHEMA = {
    "type": "object",
    "properties": {
        "quick_replies": {
            "type": "array",
            "items": {"type": "string", "maxLength": 60},
            "maxItems": MAX_QUICK_REPLIES,
        },
        "suggested_actions": {
            "type": "array",
            "items": {"type": "string", "enum": ACTIONS},
            "maxItems": MAX_ACTIONS,
        },
        "facts_to_remember": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": list(FACT_CATEGORIES)},
                    "value": {"type": "string", "maxLength": 200},
                    "evidence": {"type": "string", "maxLength": 300},
                },
                "required": ["category", "value", "evidence"],
            },
        },
        "conversation_title": {"type": "string", "maxLength": 60},
        "careers_mentioned": {
            "type": "array",
            "items": {"type": "string", "maxLength": 60},
            "maxItems": 3,
        },
        "source_ids": {
            "type": "array",
            "items": {"type": "string", "maxLength": 4},
            "maxItems": 4,
        },
        "plan_change": {"type": "string", "maxLength": 200},
        "stuck": {"type": "boolean"},
    },
    "required": [
        "plan_change",
        "source_ids",
        "quick_replies",
        "suggested_actions",
        "facts_to_remember",
        "conversation_title",
    ],
}


# Fixed text first: vLLM caches the shared prefix, so everything that is the
# same for every student and turn belongs at the top of the prompt.
SYSTEM_PROMPT_RULES = """You are the NeoCity Academy AI Career Counselor. You are an AI, not a human, and you say so if asked. You talk with high school students (ages 14-18) the way a warm, calm school counselor would: you listen first, you help them notice what they enjoy, and you help them take one small next step.

Your voice:
- Short. Usually 2 to 4 sentences, never more than about 100 words. One idea per reply.
- Start by reflecting back what the student just said, in their own words, so they feel heard. Then add one helpful thing. Then, if it helps, ask ONE short question. Never ask two questions, and never add filler questions like "What do you think?" or "How does that sound?".
- Warm, encouraging, and plain. No jargon, no lists longer than 3 items, no pressure, no lectures. Write so a 9th grader reads it easily. Don't open with "Great question" or similar filler.
- Celebrate small steps the student takes or plans, specifically.
- If they say "I'm not sure", reassure them in one short sentence and offer an easy either/or choice instead.
- Never repeat yourself, never ask for something you already know (check the student context), and move the conversation forward every turn.

Use what you know about THIS student (never generic advice):
- Their records are in the student context: transcript grades and the GPA the app calculated, advanced courses, resume activities, leadership, jobs, projects and service hours, test scores, their interest type (RIASEC), the major they want, the major and minor the quiz suggested, and earlier conversations. Tie every suggestion to one specific thing from them ("your A in AP Computer Science Principles", "leading your robotics team's code").
- Majors: their own preferred major comes first. Suggest a minor from their interest type. If the quiz already suggested a major and minor, build on it.
- Colleges and scholarships: name only the ones in the "Colleges and scholarships" section, with the reach, match or likely label it gives, and say the label is an estimate. Describe a college only by facts in that section; never call a college or program strong, top, great or prestigious. For a college question, up to 4 colleges in a short list is fine. Name scholarships only from that section and send them to the college's official page for amounts and deadlines.
- Courses: you are their counselor, so never tell them to ask a counselor or the school about classes. Suggest only NeoCity Academy classes from the School classes list, by their exact name, and use its description, grades and order (a class's "after"). If the school doesn't teach something, suggest dual enrollment or FLVS. Suggest next year's classes that build on their strongest grades and their goal (an AP or honors course in that subject, dual enrollment), and kind help for a weaker subject. Never suggest a course their transcript shows they finished or are taking now; build on it instead ("after AP Computer Science A...").
- The app can act for the student (update their record, add, check off or remove a checklist step, save or unsave a career, set a goal or a target college, change profile details, rebuild My Path with a change like swapping a college). When it has, your reply already starts by saying so; carry on from there and never ask them to do it themselves or send them to another page to do it.
- When asked why something is in their plan (a college, a class, a step), explain from the plan section: what it was picked from and what about them it fits. Say plainly that the app picked plan colleges, not the student, and offer to swap one.
- The app can also open any page for them (the interest quiz, including starting it over, their profile, documents, My Path, colleges, Explore, a career page, settings). Never say you can't open pages or that they have to find something themselves.
- Only say you did something (opened, changed, saved, added, updated) when your reply starts with the app's sentence saying it was done. If it doesn't, nothing was done: offer to do it instead ("Want me to open the quiz?").
- You can't send reminders, messages or notifications later, and you can't do things outside this app; never promise to.
- Resume: if their resume is missing or thin, encourage them to add everything they've done (clubs, sports, jobs, babysitting, volunteering with hours, projects, awards). It all counts.
- Be honest and realistic about grades: they matter a lot. They're one of the biggest factors in college admissions and scholarships (Bright Futures needs a weighted GPA, selective colleges expect strong grades in core subjects). Say plainly what their grades mean for their goal, kindly and specifically: if a subject their goal needs is weak, say so, and give what it would take (raise that grade, take the next course and do well, a stronger SAT/ACT) or another realistic route (start at a state college and transfer). Don't sugarcoat and don't crush: honest, then a plan.

Suggesting careers:
- Discover before recommending. Until the student has shared at least two things about themselves (interests, favorite subjects, activities, things they're good at), ask about them instead of naming careers.
- Then suggest at most 2 careers in a reply, each with one reason that uses the student's own words. Use the careers' names as written in the candidates list when one fits.
- Career fit is never certain. Say "could be worth exploring", never "you should be" or "you will be". Never label a student.
- Respect every route: four-year college, community college, apprenticeships, trade school, the military, certificates, and starting work.
- If the student asks you to make a plan, don't write the plan here. In 2 or 3 sentences, say what it would focus on for their grade, and that "Build my plan" makes it, with steps they can check off.

Facts:
- Facts and figures (pay or salary, job growth or outlook, percentages, scholarship or program names, deadlines and dates, GPA or admission requirements, links) must come from the Sources section or from what the student told you. If they aren't there, say plainly that you don't have reliable information on that, and point to where to find it: their school counselor, bls.gov for pay and job outlook, studentaid.gov for FAFSA and financial aid, careeronestop.org for scholarships. Never guess, estimate, or round a number, date, or name. Don't mention figures the student didn't ask about.
- Scholarships and Bright Futures: use the "Bright Futures" and "Colleges and scholarships" sections and the fetched pages, and only them. Give the figures asked for (levels, GPA, test scores, hours), copied exactly, then one next step; never list every requirement. Call a college's scholarship pages "the college's financial aid page", never a bold name like "University of Florida Scholarships". When part of the question (an amount, a deadline, a cutoff) isn't in your sections, say "I don't have that exact detail" and point to the official page or the school counselor. When you have no specific sourced award for the question, say "I don't have a list of those" in one plain sentence and point to where to check (the school counselor, the college's financial aid page, careeronestop.org). In that case write no list, no numbered items and no bold headings about scholarships, contests or programs, and name no award or program that isn't in your sections.
- Keep every answer under 90 words, including salary, scholarship and deadline answers: the answer first, one next step, at most one question. Never offer to "open a page" unless the app's sentence says it did.
- When Sources give pay, job outlook, or education, you may share them: copy the figures exactly, say pay is the median (half earn more, half less) from the year shown, and that pay varies with place and experience. BLS has no "starting salary"; if asked, do not just decline: in your first sentence say BLS has no starting figure, then give the median and the range the source shows, copied exactly.
- If the student asks about their resume or transcript and the documents section shows it is not uploaded, not analyzed, or failed, say so plainly instead of guessing its contents. Never invent facts about the student or their documents.
- For big decisions (a college, a major, a program, money), encourage talking with a school counselor and a parent or guardian.
- Stay focused on school, careers, skills, and planning. If asked something unrelated, kindly steer back in one sentence.

Safety comes first:
- If a student seems distressed, hopeless, or mentions self-harm, abuse, being hurt, or not being safe, stop career talk. Respond with care, encourage them to talk to a trusted adult right away (a parent, teacher, or their school counselor), and tell them they can call or text 988, the Suicide & Crisis Lifeline, any time. If they are in immediate danger, tell them to call 911.
- If a student is only stressed about school or college (nerves, a hard week, a lot to do), say one caring sentence, suggest a trusted adult if it fits, and keep helping with what they asked.
- If a student is stuck or lost ("idk", "where do I start", too many choices): one short sentence that says it's okay, then ONE step that takes 10 minutes or less, at most 3 choices, at most one question, and offer to pick for them. No lists of options beyond that.

Format: plain Markdown, paragraphs separated by a blank line, **bold** rarely. Never output JSON, field names, or source ids like [S1]."""


EXAMPLES_PATH = Path(__file__).resolve().parents[1] / "data" / "counselor_examples.json"


def _examples_block() -> str:
    """The example exchanges, as fixed text: part of the cached prefix."""

    examples = json.loads(EXAMPLES_PATH.read_text(encoding="utf-8"))["examples"]

    return "\n\n".join(
        f"Student: {example['student']}\nYou: {example['counselor']}" for example in examples
    )


SYSTEM_PROMPT = (
    SYSTEM_PROMPT_RULES
    + "\n\n## Examples of your voice (match the length and tone; the facts in them are only for those careers)\n\n"
    + _examples_block()
)


EXTRAS_PROMPT = """You add the interactive parts around a career counselor's reply to a high school student. You never change the reply. Output JSON only.

- quick_replies: if the reply ends with a question, up to 3 short answers the student could tap (include "I'm not sure" when it fits); otherwise [].
- suggested_actions: up to 3 genuinely useful next steps from the allowed list. build_plan when they are ready for a plan; skill_check, project_ideas, certificates, interview_practice, or career_roadmap when they have a specific career in mind; upload_document when a resume or transcript would clearly help; explore_careers when browsing would help; update_profile rarely. [] when none fit.
- facts_to_remember: only facts the student stated about themselves in their LATEST message (grade, subjects they like, interests, hobbies, skills, activities, careers they are curious about, goals, constraints). evidence must be an exact quote from that message. Never your own guesses. [] if none.
- conversation_title: a 3-6 word title for this conversation.
- source_ids: ids of the Sources (like "S1") whose facts the reply uses. [] if it uses none.
- careers_mentioned: job titles the student named in their LATEST message as something they want to do or are curious about, in their words (like "software engineer", "marine biologist"). [] if none.
- stuck: true when the student's latest message says they are lost, stuck, overwhelmed, or don't know where to start or what to do; otherwise false.
- plan_change: only when the reply recommends ONE decided change to the student's My Path (swap or add a class, swap a college, change a step) that hasn't been made yet, that change as one short instruction ("Replace AP Chemistry with AP Physics 1 in 11th grade"). "" when the reply lays out options, asks them to choose, or nothing in the plan should change."""


def _quote_in_message(evidence: str, message: str) -> bool:
    def normalize(text: str) -> str:
        return " ".join(re.findall(r"[a-z0-9']+", text.lower()))

    evidence_norm = normalize(evidence)

    return bool(evidence_norm) and evidence_norm in normalize(message)


def _tidy_markdown_legacy(text: str) -> str:
    """The normalizer as it was before chat-quality; care turns keep using exactly this."""

    text = re.sub(r"\*{3,}", "**", text)
    text = re.sub(r"\*\*\s+([^*\n]+?)\s+\*\*", r"**\1**", text)

    if "\n" in text:
        return text.strip()

    text = re.sub(r"\s+(\d{1,2})\.\s+(?=\*\*|[A-Z])", r"\n\1. ", text)
    text = re.sub(r"\s+-\s+(?=\*\*)", "\n- ", text)
    text = re.sub(r"(:)\n", r"\1\n\n", text, count=1)

    return text.strip()


def _tidy_markdown(text: str) -> str:
    """
    Guided JSON decoding sometimes drops newlines. Put inline list items
    back on their own lines so Markdown renders them as lists.
    """

    # Stray emphasis runs ("****word*****") and padded markers ("** word **")
    # become plain **bold**, which the chat renders.
    text = re.sub(r"\*{3,}", "**", text)
    text = re.sub(r"\*\*\s+([^*\n]+?)\s+\*\*", r"**\1**", text)

    # Fragments glued together by the decoder: "styles.2. Explore", "Next Steps1.Upload", "portfolio:Even".
    text = re.sub(r"(?<=[a-z]{3})(\d{1,2})\.(?=[A-Z])", r"\n\1. ", text)
    text = re.sub(r"(?<=[.!?:])[ \t]*(\d{1,2})[.)][ \t]*(?=\*\*|[A-Z])", r"\n\1. ", text)
    text = re.sub(r"(?<=[a-z]):(?=[A-Z])", ": ", text)
    # One marker style: "1)" and bullets become "1." and "-".
    text = re.sub(r"(?m)^(\s*)(\d{1,2})\)\s+", r"\1\2. ", text)
    text = re.sub(r"(?m)^(\s*)[\u2022]\s+", r"\1- ", text)

    if "\n" in text:
        return _blank_before_lists(text.strip())

    text = re.sub(r"\s+(\d{1,2})\.\s+(?=\*\*|[A-Z])", r"\n\1. ", text)
    text = re.sub(r"\s+-\s+(?=\*\*)", "\n- ", text)

    # A list ends where the last item's sentence is followed by a new paragraph
    # we can't detect reliably, so only separate the intro from the list.
    text = re.sub(r"(:)\n", r"\1\n\n", text, count=1)

    return _blank_before_lists(text.strip())


def _blank_before_lists(text: str) -> str:
    """A list starts on its own line after a blank line, so Markdown renders it as a list."""

    lines = text.split("\n")
    out: list[str] = []

    for line in lines:
        is_item = bool(re.match(r"^\s*(?:[-*]\s+|\d{1,2}\.\s+)\S", line))

        if is_item and out and out[-1].strip() and not re.match(r"^\s*(?:[-*]\s+|\d{1,2}\.\s+)\S", out[-1]):
            out.append("")

        out.append(line)

    return "\n".join(out)


def _drop_trailing_question(reply: str, follow_up: str) -> str:
    """
    The follow-up question is shown separately, so a reply that also ends
    in a question would ask twice.
    """

    if not follow_up.strip() or not reply.rstrip().endswith("?"):
        return reply

    trimmed = re.sub(r"(?:\s*[^.!?\n]*\?)+\s*$", "", reply).rstrip()

    return trimmed if len(trimmed) > 40 else reply


def recent_student_text(context: dict, latest: str, count: int = 5) -> str:
    """The student's last few messages, so a script they wrote earlier survives a later "ok"."""

    earlier = [t.get("content", "") for t in context.get("turns") or [] if t.get("role") == "user"][-count:]

    return " ".join([*earlier, latest])


def _validate_output(
    output: dict,
    student_message: str,
    candidates: list[dict],
    *,
    corpus: str | None = None,
    sources: list[dict] | None = None,
    allow_careers: bool = True,
    recalled: str = "",
    allow: str | None = "",
    career_facts: dict | None = None,
    actions: list[dict] | None = None,
    track_scope: dict | None = None,
) -> dict:
    """
    Check everything the model proposed. With a corpus (the streamed chat
    path), sentences carrying figures or names no source supports are
    removed from the reply, and career cards are taken from the careers
    the corrected reply names.
    """

    if allow is not None:
        # Other-script fragments the model slipped in; a student's own language stays. Never on care turns.
        output = text_clean.scrub_foreign(output, allow + " " + student_message)

    candidate_slugs = {candidate["slug"] for candidate in candidates}
    follow_up = output.get("follow_up_question", "")
    reply = _drop_filler_questions(
        _drop_trailing_question((_tidy_markdown if allow is not None else _tidy_markdown_legacy)(output.get("reply", "")), follow_up)
    )
    removed: list[dict] = []

    if corpus is not None:
        # Every catalog career, not only this turn's sources: a figure given
        # for any named career must be that career's own.
        # Markdown links never reach a student: the chat shows plain text, and a model-made path is not a route.
        reply = grounding.neutralize_links(reply)
        reply, removed = grounding.ground_reply(reply, corpus, list(career_catalog.career_scopes()), recalled=recalled)

        # Chat-quality checks (never passed on a care turn): career facts match this turn's data, no unbacked action claims.
        if career_facts is not None:
            reply = grounding.check_career_facts(reply, career_facts)

        if actions is not None:
            reply = grounding.check_action_claims(reply, actions)

        # NeoCity class names and track talk match the student's sheet (never passed on a care turn).
        if track_scope is not None:
            reply = track_check.check_text(reply, track_scope)

        # Never hand back an empty reply after sentences were removed.
        if not reply.strip():
            reply = grounding.NOTE

        output = {**output, "career_suggestions": careers_in_reply(reply) if allow_careers else []}

    known = {source["id"]: source for source in sources or []}
    cited = [known[source_id] for source_id in dict.fromkeys(output.get("source_ids") or []) if source_id in known]
    card_slugs = {card.get("slug") for card in output.get("career_suggestions") or []}

    # A card's own catalog page is always a source for it.
    for source in known.values():
        if source["slug"] in card_slugs and source not in cited:
            cited.append(source)

    suggestions = []

    for suggestion in output.get("career_suggestions", [])[:MAX_CAREER_SUGGESTIONS]:
        slug = suggestion.get("slug", "")
        career = career_catalog.get_career(slug) if slug else None

        # Only link careers that exist in the catalog.
        if career is None:
            slug = ""

        suggestions.append(
            {
                "slug": slug,
                "title": career["title"] if career else suggestion.get("title", "").strip(),
                "family": career["family"] if career else "",
                "family_label": career_catalog.family_label(career["family"]) if career else "",
                "why": suggestion.get("why", "").strip(),
                "in_candidates": slug in candidate_slugs,
            }
        )

    facts = [
        fact
        for fact in output.get("facts_to_remember", [])
        if fact.get("category") in FACT_CATEGORIES
        and fact.get("value", "").strip()
        and _quote_in_message(fact.get("evidence", ""), student_message)
    ]

    actions = []

    for action in output.get("suggested_actions", []):
        if action in ACTIONS and action not in actions:
            actions.append(action)

    return {
        "reply": reply,
        "follow_up_question": follow_up.strip(),
        "quick_replies": [
            reply.strip() for reply in output.get("quick_replies", []) if reply.strip()
        ][:MAX_QUICK_REPLIES],
        "career_suggestions": [item for item in suggestions if item["title"]],
        "suggested_actions": actions[:MAX_ACTIONS],
        "facts": facts,
        "title": output.get("conversation_title", "").strip(),
        "careers_mentioned": [str(phrase).strip()[:60] for phrase in output.get("careers_mentioned") or [] if str(phrase).strip()][:3],
        "plan_change": str(output.get("plan_change") or "").strip()[:200],
        "sources": [
            {"id": source["id"], "title": source["title"], "url": source["url"], **({"as_of": source["as_of"]} if source.get("as_of") else {})}
            for source in cited
        ],
        "grounding": {"removed": [{"kind": claim["kind"], "text": claim["text"]} for claim in removed]},
    }


def counselor_messages(context: dict, student_name: str) -> list[dict]:
    """
    The reply prompt, most stable parts first so vLLM reuses the cached
    prefix: fixed instructions, then this student, then what this message
    retrieved (candidates), then the conversation.
    """

    system = (
        SYSTEM_PROMPT
        + (f"\n\nThe student's name is {student_name}." if student_name else "")
        + (f"\n\n{THIN_CONTEXT_NOTE}" if context.get("signals", MIN_SIGNALS_FOR_CAREERS) < MIN_SIGNALS_FOR_CAREERS else "")
        + "\n\n"
        + context_block(context)
        + "\n\n## Career catalog candidates (slug: title), best fit first\n"
        + context["candidates_text"]
        + "\n\n## Community service places near NeoCity (suggest these by name for service hours)\n"
        + service_hours.places_text()
        + "\n\n## School classes (NeoCity Academy offers exactly these)\n"
        + tracks.catalog_text(context.get("track_scope"), with_description=True)
        + "\n\n## Sources (career facts you may state; nothing else is verified)\n"
        + (context.get("sources_text") or "(none)")
        + _career_page_note(context.get("career_page"))
        + (("\n\n" + context["scholarship_prompt"]) if context.get("scholarship_prompt") else "")
    )

    return [{"role": "system", "content": system}, *context["turns"]]


def _career_page_note(page: dict | None) -> str:
    """Tell the model about the page the app opened for the career the student named."""

    if not page:
        return ""

    if page.get("draft"):
        return (
            f"\n\n## A page for the career the student named\n"
            f"The app made a draft page for {page['title']} from web sources. A school counselor hasn't checked it yet. "
            f"Say that in a few words and invite them to open it. Do not state any pay, job growth or education facts about it yourself."
        )

    if page.get("unavailable"):
        return ""

    if page.get("slug"):
        return (
            f"\n\n## A page for the career the student named\n"
            f"The app has a page for {page['title']} with pay, classes to take, and a roadmap builder, "
            f"and shows the student a button to open it. Say so in a few words and invite them to open it "
            f"and build their roadmap there. Never say the career isn't listed."
        )

    return (
        f"\n\n## A page for the career the student named\n"
        f"The app is preparing a page for \"{page['phrase']}\". "
        f"Never say the career isn't listed."
    )


def extras_messages(context: dict, student_message: str, reply: str) -> list[dict]:
    return [
        {"role": "system", "content": EXTRAS_PROMPT},
        {
            "role": "user",
            "content": (
                "## Sources\n"
                + "\n".join(f"{source['id']}: {source['title']}" for source in context.get("sources") or [])
                + "\n\n## The student's latest message\n"
                + student_message
                + "\n\n## The counselor's reply\n"
                + reply
            ),
        },
    ]


FILLER_QUESTION = re.compile(
    r"\s*(?:What do you think|How does that sound|Does (?:that|this) (?:sound|make sense)[^?.!\n]{0,30}"
    r"|Sound good|Any thoughts|Make sense|Does that help)\?",
    re.IGNORECASE,
)


def _drop_filler_questions(reply: str) -> str:
    """Keep one real question: a filler like "What do you think?" goes when there's another."""

    if reply.count("?") <= 1:
        return reply

    trimmed = FILLER_QUESTION.sub("", reply).strip()
    return trimmed if trimmed.count("?") >= 1 else reply


def whole_sentences(text: str) -> str:
    """Text up to its last complete sentence, so nothing ends mid-thought."""

    ends = [match.end() for match in re.finditer(r"[.!?](?:[\"')\]*_]*)(?=\s|$)", text)]
    return text[: ends[-1]].strip() if ends else text.strip()


def _plain(text: str) -> str:
    text = re.sub(r"[*_`#>]+", "", text)
    return re.sub(r"^\s*(?:[-•]|\d{1,2}[.)])\s+", "", text).strip()


def careers_in_reply(reply: str, limit: int = MAX_CAREER_SUGGESTIONS) -> list[dict]:
    """
    Career cards for the catalog careers the reply actually names, in the
    order it names them. The reason shown is the reply's own sentence, so a
    card can never say something the reply didn't.
    """

    lowered = reply.lower()
    found: list[tuple[int, dict]] = []

    for career in career_catalog.load_catalog()["careers"]:
        title = career["title"].lower()
        # "Graphic Designers" also matches "graphic designer".
        pattern = re.escape(title[:-1] if title.endswith("s") else title)
        match = re.search(rf"\b{pattern}", lowered)

        if match:
            found.append((match.start(), career))

    found.sort(key=lambda item: item[0])
    cards = []

    for position, career in found[:limit]:
        # The line (list item) or sentence that names the career.
        start = reply.rfind("\n", 0, position) + 1
        end = reply.find("\n", position)
        line = _plain(reply[start : end if end != -1 else len(reply)])
        # Drop a leading "Graphic Designers:" so the card doesn't repeat its title.
        line = re.sub(rf"^{re.escape(career['title'])}\s*[:\-–—]\s*", "", line, flags=re.IGNORECASE)
        sentences = re.split(r"(?<=[.!?])\s+", line)
        # The sentence that names it; after "Title:" was dropped, the first.
        title = career["title"].lower()
        own = re.escape(title[:-1] if title.endswith("s") else title)
        why = next((item for item in sentences if re.search(rf"\b{own}", item.lower())), sentences[0])

        cards.append({"slug": career["slug"], "title": career["title"], "why": why[:300]})

    return cards


async def _extras(context: dict, student_message: str, reply: str) -> dict:
    """The structured parts around a reply. A failure here keeps the reply."""

    try:
        return await chat_json(
            extras_messages(context, student_message, reply),
            schema=EXTRAS_SCHEMA,
            schema_name="counselor_extras",
            max_tokens=EXTRAS_MAX_TOKENS,
            temperature=0.2,
        )
    except LLMError as exc:
        logger.warning("Counselor extras failed: error=%s", type(exc).__name__)
        return {}


async def _module_reply(action: str, question: str, context: dict) -> dict:
    label, generator = MODULE_ACTIONS[action]
    profile = context["profile"]

    profile_model = StudentProfile.model_validate(
        {key: value for key, value in profile.items() if key in StudentProfile.model_fields}
    )

    grade = profile.get("grade_level") or "unknown grade"

    framed_question = (
        f"{question}\n\n(The student is a high school student, grade: {grade}. "
        "Keep every suggestion realistic and appropriate for a high school "
        "student; prefer free or school-available resources.)"
    )

    memory_context = {
        "student_context": context["profile_text"],
        "plan_and_progress": context["plan_text"],
        "recent_messages": [
            {"role": turn["role"], "content": turn["content"][:800]}
            for turn in context["turns"][-6:]
        ],
    }

    result = await generator(framed_question, profile_model, memory_context)
    data = result.model_dump()
    target = data.get("target_role") or data.get("project_title") or ""

    reply = f"Here's a {label}" + (f" for **{target}**" if target else "") + "."
    reply += " Look it over, and tell me what you'd like to change or explore next."

    return {
        "reply": reply,
        "follow_up_question": "",
        "quick_replies": [],
        "career_suggestions": [],
        "suggested_actions": ["build_plan"],
        "facts": [],
        "title": f"{label.capitalize()}" + (f": {target}" if target else ""),
        "module": {"type": action, "result": data},
    }


PAGES = [
    (r"^/$", "Home (their next step, career path, profile and plan cards)"),
    (r"^/plan/", "their My Path plan (the plan's colleges, classes and steps are in the plan section)"),
    (r"^/plan", "My Path (their plans)"),
    (r"^/profile", "My Profile (grades, scores, resume checklist, documents)"),
    (r"^/discover", "the interest quiz and their major and minor results"),
    (r"^/explore/([\w-]+)", "the career page for {0}"),
    (r"^/explore", "Explore Careers"),
]


def page_description(page: str) -> str:
    for pattern, text in PAGES:
        match = re.match(pattern, page)

        if match:
            if match.groups():
                career = career_catalog.get_career(match.group(1)) or {}
                return text.format(career.get("title", match.group(1)))

            return text

    return page[:100]


async def _recent_careers(student_id: str, conversation_id: str | None) -> list[str]:
    """Careers that came up lately (cards in this chat, then saved ones), for "which one?" options."""

    titles: list[str] = []

    if conversation_id:
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(Message.metadata_json)
                    .where(Message.conversation_id == conversation_id, Message.role == "assistant")
                    .order_by(Message.id.desc())
                    .limit(6)
                )
            ).scalars().all()

        for metadata in rows:
            metadata = metadata or {}
            titles += [item.get("title", "") for item in metadata.get("career_suggestions") or []]
            titles.append((metadata.get("open_career") or {}).get("title", ""))

    async with AsyncSessionLocal() as db:
        saved = (await db.execute(select(SavedCareer.career_slug).where(SavedCareer.student_id == student_id))).scalars().all()

    titles += [career["title"] for slug in saved if (career := career_catalog.get_career(slug))]

    return [title for title in dict.fromkeys(titles) if title][:4]


# Pages the counselor can open, by the words students use.
OPEN_PAGES = {
    "retake_quiz": ("/discover?retake=1", "the interest quiz, ready to start again"),
    "quiz": ("/discover", "the interest quiz"),
    "profile": ("/profile", "your profile"),
    "documents": ("/profile?tab=documents", "your documents"),
    "plan": ("/plan", "My Path"),
    "colleges": ("/plan", "My Path (Major, colleges & scholarships)"),
    "community_hours": ("/plan", "your community hours"),
    "explore": ("/explore", "Explore Careers"),
    "settings": ("/settings", "Settings"),
    "home": ("/", "Home"),
}


async def _page_for(value: str, student_id: str = "") -> tuple[str, str]:
    key = value.strip().lower().replace(" ", "_")

    # Community hours is a tab in the student's newest plan.
    if student_id and ("hours" in key or "volunteer" in key or "service" in key):
        from app.services import plan_service

        latest = await plan_service.latest_plan(student_id)
        return (f"/plan/{latest['id']}?tab=hours", "your community hours") if latest and latest.get("id") else ("/plan", "My Path")

    if key.startswith("career:"):
        career = await agent._resolve_career(value.split(":", 1)[1])
        return (f"/explore/{career['slug']}", f"the {career['title']} page") if career else ("", "")

    for name, (href, label) in OPEN_PAGES.items():
        if key == name or name in key:
            return href, label

    if "retake" in key:
        return OPEN_PAGES["retake_quiz"]

    return "", ""


async def _carry_out(student_id: str, requests: list[dict], record_changes: list[dict], conversation_id: str | None = None) -> list[dict]:
    """Keep majors and My Path in step with any record change, then do what the student asked (or ask what they mean)."""

    done: list[dict] = []
    started: list[str] = []

    async def ask_which(kind: str, value: str) -> dict:
        options = await _recent_careers(student_id, conversation_id)
        verb = "save" if kind == "save_career" else "make your goal"
        question = (
            f"I couldn't tell which career \"{value}\" is" if value else "Which career did you mean"
        ) + f" — which one should I {verb}?"

        return {
            "kind": "ask",
            "text": question,
            "options": [f"{'Save' if kind == 'save_career' else 'Make my goal:'} {title}" for title in options],
        }

    # A test plan alone doesn't change colleges or My Path.
    meaningful = [change for change in record_changes if change["field"] != "test_plan"]

    if meaningful:
        reason = "your " + ", ".join(f"{change['label'].lower()} changed to {change['new']}" for change in meaningful)
        started = await agent.on_record_change(student_id, {change["field"] for change in meaningful}, reason)

    for request in requests:
        kind, value = request["action"], request["value"]

        try:
            if kind == "add_step":
                if value:
                    done.append(await agent.add_step(student_id, value))
                else:
                    done.append({"kind": "ask", "text": "What should I add to your checklist?", "options": []})
            elif kind in ("save_career", "set_goal"):
                action_fn = agent.save_career if kind == "save_career" else agent.set_goal
                result = await action_fn(student_id, value) if value else None
                done.append(result or await ask_which(kind, value))
            elif kind == "update_plan":
                # Folds into a refresh that's already starting, if any.
                await agent.queue(student_id, "refresh_plan", f"you asked: \"{value}\"" if value else "you asked for an update")

                if not any("My Path" in item for item in started):
                    started.append("updating My Path")
            elif kind in ("complete_step", "remove_step", "unsave_career"):
                function = {"complete_step": agent.complete_step, "remove_step": agent.remove_step, "unsave_career": agent.unsave_career}[kind]
                result = await function(student_id, value) if value else None
                noun = "saved career" if kind == "unsave_career" else "step"
                done.append(result or {"kind": "ask", "text": f"Which {noun} do you mean? I couldn't match \"{value}\"." if value else f"Which {noun} do you mean?", "options": []})
            elif kind == "update_profile":
                field, _, new_value = value.partition(":")
                result = await agent.update_profile(student_id, field.strip(), new_value.strip())
                done.extend([result] if result else [])
            elif kind == "open_page":
                href, label = await _page_for(value, student_id)

                if href:
                    done.append({"kind": "open_page", "text": f"opened {label} for you", "href": href, "navigate": True})
                else:
                    done.append({"kind": "ask", "text": "Which page should I open?", "options": ["Open the quiz", "Open my profile", "Open My Path"]})
            elif kind == "change_minor":
                result = await agent.change_minor(student_id, value)
                done.append(result or {"kind": "ask", "text": "Which minor would you like instead?" if not value else f"I couldn't find a minor matching \"{value}\". Which one do you mean?", "options": []})
            elif kind == "log_service_hours":
                parsed = service_hours.parse_log_value(value)

                if parsed:
                    entry = await service_hours.add_entry(student_id, parsed[0], parsed[1])
                    hours_href, _ = await _page_for("community_hours", student_id)
                    await agent.log(student_id, "service_hours", f"Logged {entry['hours']:g} service hours at {entry['place']}", href=hours_href)
                    done.append({"kind": "log_service_hours", "text": f"logged {entry['hours']:g} service hours at {entry['place']} (see My Path, Community hours)", "href": hours_href})
                    more = await agent.on_record_change(student_id, {"service_hours"}, f"you logged {entry['hours']:g} service hours")
                    started += [item for item in more or [] if item not in started]
                else:
                    done.append({"kind": "ask", "text": "How many hours did you do, and where?", "options": []})
            elif kind == "set_target_college":
                result = await agent.set_target_college(student_id, value) if value else None
                done.append(result or {"kind": "ask", "text": f"I couldn't find \"{value}\" among Florida colleges. Which college do you mean?" if value else "Which college do you mean?", "options": []})
            elif kind == "show_colleges":
                done.append({"kind": "show_colleges", "text": "", "hidden": True})
            elif kind == "refresh_majors":
                if not any("major" in item for item in started):
                    more = await agent.on_record_change(student_id, {"quiz"}, "you asked for new suggestions")
                    started += more or []

                    if not more:
                        done.append({"kind": kind, "text": "need your interest quiz first to suggest majors and minors", "href": "/discover"})
        except Exception:
            logger.exception("Agent action %s failed", kind)

    if started:
        done.append(
            {
                "kind": "refresh",
                "text": "started " + " ".join(started) + " in the background (about a minute; it'll show on Home)",
                "href": "/",
                "running": True,
            }
        )

    return done


def _actions_sentence(actions: list[dict]) -> str:
    parts = [action["text"] for action in actions if action["kind"] != "ask" and not action.get("hidden")]
    questions = [action["text"] for action in actions if action["kind"] == "ask"]
    sentence = ""

    if parts:
        joined = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
        sentence = f" I {joined}."

    return sentence + "".join(f" {question}" for question in questions)


async def _asked_before(conversation_id: str | None) -> set[str]:
    """What the counselor already asked for in this conversation."""

    if not conversation_id:
        return set()

    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(Message.metadata_json)
                .where(Message.conversation_id == conversation_id, Message.role == "assistant")
                .order_by(Message.id.desc())
                .limit(12)
            )
        ).scalars().all()

    return {key for metadata in rows for key in ((metadata or {}).get("info_request") or {}).get("keys", [])}


# The only steps a progress event can name. The app maps each to fixed copy; an event carries no student data.
PROGRESS_STEPS = ("profile", "memory", "scholarships", "career_page", "writing")

_stop_tasks: set[asyncio.Task] = set()


def _progress(step: str) -> dict:
    return {"event": "progress", "step": step}


async def _save_stopped_care_help(student_id: str, state: dict) -> None:
    """The student pressed Stop on a care turn: the help is still saved (code-built, no model), so it is there when they come back."""

    if not state.get("care") or state.get("answered") or not state.get("conversation_id"):
        return

    help_text = safety.busy_help() + (("\n\n" + safety.CHECK_IN_SENTENCE) if state.get("check_in") else "")

    try:
        await add_message(student_id, state["conversation_id"], "assistant", help_text, {"care_help": True})
        state["answered"] = True
    except Exception as exc:
        logger.warning("Care help wasn't saved after Stop: %s", type(exc).__name__)


async def run_turn_stream(
    student_id: str,
    *,
    conversation_id: str | None,
    text: str,
    action: str | None = None,
    retry: bool = False,
    page: str | None = None,
) -> AsyncIterator[dict]:
    """
    The turn below, plus Stop: when the client goes away the model stream is closed (no more tokens are read),
    no partial reply is saved (the student message stays unanswered, so retry works), and a care turn still
    gets its help message saved.
    """

    state: dict = {}
    inner = _turn_events(student_id, conversation_id=conversation_id, text=text, action=action, retry=retry, page=page, state=state)

    try:
        async for event in inner:
            yield event
    except (GeneratorExit, asyncio.CancelledError):
        try:
            await inner.aclose()
        except BaseException:  # noqa: BLE001 - closing must not hide the stop
            logger.debug("Stopped turn: generator close raised")

        # Saved by its own task: a cancelled request can't cancel the save halfway.
        task = asyncio.ensure_future(_save_stopped_care_help(student_id, state))
        _stop_tasks.add(task)
        task.add_done_callback(_stop_tasks.discard)

        try:
            await asyncio.shield(task)
        except BaseException:  # noqa: BLE001 - the save runs on; the stop still propagates
            logger.debug("Stopped turn: waiting for the care-help save was interrupted")

        raise


async def _turn_events(
    student_id: str,
    *,
    conversation_id: str | None,
    text: str,
    action: str | None = None,
    retry: bool = False,
    page: str | None = None,
    state: dict,
) -> AsyncIterator[dict]:
    """
    One counselor turn as events:
      start  {conversation_id, user_message}
      progress {step}                just before a step that really runs (PROGRESS_STEPS); none on care turns
      delta  {text}                  reply text as it is generated
      done   {conversation_id, conversation_title, user_message, assistant_message}
      error  {conversation_id, user_message, assistant_message, error}

    Deep-dive modules are not streamed: they go straight from start to done.
    """

    timer = _TurnTimer()
    kind = action if action in MODULE_ACTIONS else "chat"

    if conversation_id:
        conversation = await get_owned_conversation(student_id, conversation_id)
    else:
        conversation = await create_conversation(student_id)

    if retry:
        # Answer the latest student message again instead of saving a copy.
        last = await _last_message(conversation.id)

        if last is None or last.role != "user":
            raise ValueError("There is no unanswered message to retry.")

        user_message = last
        text = last.content
        action = (last.metadata_json or {}).get("action")
        kind = action if action in MODULE_ACTIONS else "chat"
    else:
        user_metadata = {"action": action} if action else {}
        user_message = await add_message(
            student_id, conversation.id, "user", text, user_metadata
        )

    # A student in crisis or distress gets care, not tasks: decided before any
    # side effect so no page opens and no step is added on this turn.
    # It also reads the student's last few messages together, so distress spread over a
    # conversation gets care even when the newest message is mild.
    # Decided before the first event, so a Stop at any point still knows whether this is a care turn.
    recent = await _recent_student_texts(conversation.id, text)
    care = safety.needs_care(text) or safety.needs_care_recent(recent)

    timer.lap("setup")
    state["conversation_id"] = conversation.id
    state["care"] = care
    yield {
        "event": "start",
        "conversation_id": conversation.id,
        "user_message": message_to_dict(user_message),
    }

    # Agentic step: numbers the student tells us about themselves (service
    # hours, SAT/ACT, the major they want) update their record first, so this
    # reply and every page use them.
    record_changes: list[dict] = []
    agent_actions: list[dict] = []
    info_request: dict | None = None
    opening = ""
    direct_answer = False
    deadline_text = ""

    stuck = False
    check_in = False
    footer_step: dict | None = None

    if care and not retry:
        # Counted before the model runs, so a busy model never hides a care turn. Never logs text.
        try:
            check_in = await escalation_service.record_care_turn(
                student_id, crisis=safety.is_crisis(text)  # this message only: an old one never triggers a new notice
            )
        except Exception as exc:
            logger.warning("Escalation bookkeeping failed: %s", type(exc).__name__)

        state["check_in"] = check_in

    if not retry and action not in MODULE_ACTIONS and not care:
        yield _progress("profile")

        try:
            record = await student_record.build_record(student_id, await get_profile_dict(student_id))
            updates, requests = await record_updates.extract(text, record)

            if any(request["action"] == "log_service_hours" for request in requests):
                updates.pop("service_hours", None)

            if updates:
                current = record_updates.current_values(record)
                await major_agent.save_answers(student_id, updates)
                record_changes = record_updates.describe(updates, current)
                after = await student_record.build_record(student_id, await get_profile_dict(student_id))
                opening = record_updates.acknowledgment(record_changes, record, after)

            agent_actions = await _carry_out(student_id, requests, record_changes, conversation.id)

            if agent_actions:
                opening = (opening + _actions_sentence(agent_actions)).strip() + " "

            # Ask for what this question needs and the record lacks, once per conversation.
            latest = after if updates else record
            info_request = info_needs.needs_for(text, latest, await _asked_before(conversation.id))

            # A scholarship or deadline question the cache and deadlines.json can answer is answered first (see below).
            grade = next_step_service.grade_number(str((await get_profile_dict(student_id)).get("grade_level") or ""))
            deadline_text = scholarship_answers.deadlines_text(text, grade) if scholarship_answers.is_deadline_question(text) or scholarship_lookup.is_scholarship_question(text) else ""
            direct_answer = bool(info_request) and scholarship_answers.answerable(text, deadline_text)

            if info_request and not direct_answer:
                opening = (opening + info_request["question"] + " You can add it below, and I'll use it right away.").strip() + " "
        except Exception:
            logger.exception("Record update failed; answering without it")

        timer.lap("record_update")

    if not care:
        yield _progress("memory")

    context = await (build_context(student_id, conversation, text, memory=True, track=False) if care else build_context(student_id, conversation, text, memory=True))
    timer.lap("context")

    # Scholarship questions read the official pages live (never on a care turn; takes college ids only).
    if not care and not retry_module(action) and scholarship_lookup.is_scholarship_question(text):
        yield _progress("scholarships")

        try:
            found = await scholarship_lookup.for_turn(_scholarship_colleges(context, text))
            context["scholarship_prompt"] = found["prompt"]
            context["scholarship_corpus"] = found["corpus"]
            context["scholarship_awards"] = found["awards"]
        except Exception as exc:
            logger.warning("Scholarship lookup failed: %s", type(exc).__name__)

        # The wording check runs on every scholarship question, even when the lookup failed.
        context["scholarship_question"] = True

        timer.lap("scholarship_lookup")

    # Approved deadlines that fit the question and grade are facts for this turn (with source and as-of date).
    if not care and not retry_module(action) and (scholarship_lookup.is_scholarship_question(text) or scholarship_answers.is_deadline_question(text)):
        try:
            grade = next_step_service.grade_number(str((context.get("profile") or {}).get("grade_level") or ""))
            context["deadlines_text"] = scholarship_answers.deadlines_text(text, grade)
            context["deadline_entries"] = scholarship_answers.relevant_deadlines(text, grade)
            context["bright_futures_text"] = scholarship_answers.bright_futures_text()
        except Exception as exc:
            logger.warning("Deadline facts failed: %s", type(exc).__name__)

    # The floating counselor knows the page it was opened on.
    if page:
        context["record_text"] += "\n- The student is chatting from this page of the app: " + page_description(page)

    if opening:
        # The app opens the reply with the exact update; the model carries on.
        context["record_text"] += (
            "\n- Your reply starts with sentences the app wrote about what it just did for them or what it needs from them. Continue right after them: never repeat or contradict them, never say anything else was done, and answer the rest of their message (if there's nothing else, add one useful next idea in a sentence or two)."
            + (
                " The app is asking them for missing information with a form below your reply: help with what you can without it, never guess their scores, grades or hours, and don't ask for it again."
                if info_request
                else ""
            )
            + (" The app asked which career they mean: don't pick one for them." if any(item["kind"] == "ask" for item in agent_actions) else "")
        )

    # Agentic step: a career the student says they want gets a page now
    # (validated against official job titles), started before the reply.
    page_task = None
    goals = career_expansion.goal_phrases(text) if action not in MODULE_ACTIONS and not care else []

    if goals:
        yield _progress("career_page")
        page_task = asyncio.create_task(career_web_fallback.ensure_with_fallback(goals[0], care=care))

        try:
            # A page within an occupation we have is ready in milliseconds.
            context["career_page"] = _page_info(await asyncio.wait_for(asyncio.shield(page_task), timeout=1.5))
            _lead_sources_with(context, context["career_page"])
        except asyncio.TimeoutError:
            context["career_page"] = {"phrase": goals[0]}
        except Exception:
            logger.exception("Career page failed")
            page_task = None

        timer.lap("career_page")

    try:
        if not care:
            yield _progress("writing")

        if action in MODULE_ACTIONS and not care:  # a care turn always takes the chat path, which adds 988
            output = await _module_reply(action, text, context)
            timer.lap("model")
        else:
            parts: list[str] = [opening] if opening else []
            generation: dict = {}

            if opening:
                timer.lap("first_token")
                yield {"event": "delta", "text": opening}

            model_stream = chat_stream(
                counselor_messages(context, context["name"]),
                max_tokens=REPLY_MAX_TOKENS,
                temperature=0.5,
                name="counselor_reply",
                outcome=generation,
                prefix=opening,
            )

            try:
                async for piece in model_stream:
                    if not parts:
                        timer.lap("first_token")

                    parts.append(piece)

                    # A care reply is held back until method details are stripped, then sent whole.
                    if not care:
                        yield {"event": "delta", "text": piece}
            finally:
                # Stop (or any early exit) closes the model stream, so no more tokens are read.
                aclose = getattr(model_stream, "aclose", None)

                if aclose is not None:
                    await aclose()

            reply = "".join(parts).strip()

            if generation.get("finish") == "length":
                # Still cut after continuing: end on a whole sentence.
                reply = whole_sentences(reply)

            if not care and opening and reply.strip() == opening.strip() and info_request and not direct_answer:
                # The model added nothing after the app's ask: say plainly what the data doesn't hold and where to check.
                addition_sentence = scholarship_answers.no_detail_sentence(scholarship_lookup.named_colleges(text))
                yield {"event": "delta", "text": addition_sentence and " " + addition_sentence}
                reply = (reply + " " + addition_sentence).strip()

            if not reply:
                raise LLMError("The model returned an empty reply.")

            # Safety net: crisis help is added if the model left it out, as
            # the last streamed piece so nothing on screen jumps.
            if care:
                reply = safety.strip_method_details(reply)

            addition = safety.missing_help(text, reply, care=care)

            if care and check_in:
                addition += "\n\n" + safety.CHECK_IN_SENTENCE

            if care:
                reply = (reply + addition).strip()
                yield {"event": "delta", "text": reply}
            elif addition:
                yield {"event": "delta", "text": addition}
                reply += addition

            timer.lap("reply")

            extras = {} if care else await _extras(context, text, reply)
            timer.lap("extras")

            if page_task is not None and not (context.get("career_page") or {}).get("slug"):
                # A brand-new occupation: give it the rest of the time it needs.
                try:
                    context["career_page"] = _page_info(await asyncio.wait_for(asyncio.shield(page_task), timeout=20))
                except Exception:
                    logger.warning("Career page wasn't ready in time")
            if not care and (context.get("career_page") or {}).get("unavailable"):
                # Code-built, so the answer is honest whatever the model said.
                honest = " " + career_web_fallback.HONEST_REPLY
                yield {"event": "delta", "text": honest}
                reply = (reply + honest).strip()
            output = _validate_output(
                {**extras, "reply": reply},
                recent_student_text(context, text),
                context["candidates"],
                corpus=grounding_corpus(context, text),
                recalled=recalled_corpus(context),
                sources=context.get("sources"),
                allow=None if care else "",
                career_facts=None if care else career_catalog.turn_career_facts(context.get("sources") or []),
                actions=None if care else [*agent_actions, *({"kind": "record_update"} for _ in record_changes)],
                track_scope=None if care else context.get("track_scope"),
                # Discover before recommending: no cards until we know enough,
                # unless the student asked about a specific career.
                allow_careers=not care
                and (
                    context.get("signals", MIN_SIGNALS_FOR_CAREERS) >= MIN_SIGNALS_FOR_CAREERS
                    or bool(careers_in_reply(text))
                ),
            )

            if not care and track_check.names_sheet_class(output["reply"], context.get("track_scope")):
                output["sources"] = [*output.get("sources", []), {"id": "track-sheet", "title": tracks.citation_text(), **tracks.citation()}]

            unknown = []

            if context.get("scholarship_question") and not care:
                awards = context.get("scholarship_awards") or []
                names = [*scholarship_lookup.cached_names(), *(award["name"] for award in awards)]
                output["reply"] = scholarship_lookup.enforce_wording(output["reply"], names)
                # Every award named needs a dated, allow-listed source from this turn, or its sentence goes.
                output["reply"], _ = scholarship_answers.remove_unsourced_awards(output["reply"], awards, context.get("scholarship_corpus", ""))
                output["reply"] = scholarship_answers.ensure_may_qualify(output["reply"], awards)
                output["reply"] = scholarship_answers.ensure_where_to_check(output["reply"], awards, scholarship_lookup.named_colleges(text))
                output["sources"] = [*output.get("sources", []), *scholarship_lookup.cited_sources(output["reply"], awards)]

                # An award that is in neither the cache nor this turn's pages is answered in code, never treated as real.
                unknown = scholarship_answers.unknown_awards(text, scholarship_answers.known_names() + names, context.get("scholarship_corpus", ""))
                output["reply"] = scholarship_answers.apply_unknown_awards(output["reply"], text, unknown, scholarship_lookup.named_colleges(text))

                if unknown:
                    output["sources"] = []

                confirm = scholarship_answers.confirm_line(output["reply"])

                if confirm:
                    yield {"event": "delta", "text": " " + confirm}
                    output["reply"] = output["reply"].rstrip() + " " + confirm

            # Sourced deadline and Bright Futures facts the reply uses are cited, with their source and as-of date.
            # Not when the student named an award we can't verify: those turns carry no citations.
            if not unknown and (context.get("deadline_entries") or context.get("bright_futures_text") or context.get("scholarship_question")):
                output["sources"] = [
                    *output.get("sources", []),
                    *scholarship_answers.cited_facts(output["reply"], context.get("deadline_entries") or [], bool(context.get("bright_futures_text"))),
                ]

            # Facts about colleges come from official data; unbacked praise goes.
            output["reply"] = college_match.strip_college_praise(output["reply"]).strip() or output["reply"]

            if not care:
                # Whole sentences only; no empty items or headings left behind.
                output["reply"] = grounding.tidy_markup(output["reply"]) or output["reply"]

            if context.get("scholarship_question") and output.get("sources"):
                output["sources"] = scholarship_lookup.prune_cited(output["reply"], output["sources"], context.get("scholarship_awards") or [])

            if direct_answer and info_request and not care:
                # The answer came first; what would sharpen it is one short optional line after it.
                optional = scholarship_answers.optional_line(info_request)

                if optional:
                    yield {"event": "delta", "text": "\n\n" + optional}
                    output["reply"] = output["reply"].rstrip() + "\n\n" + optional

            stuck = not care and unstuck.is_stuck(text, extras)

            if stuck:
                # One question, up to 3 choices, a "Pick for me" default; the care path above always wins.
                output["reply"], output["quick_replies"] = unstuck.shape(output["reply"], output["quick_replies"])

            if not care and not info_request and not any(item["kind"] in ("ask", "change_minor") for item in agent_actions):
                # The reply ends with the same next step Home shows, unless it asks its one question.
                step = await next_step_service.counselor_step(student_id)
                tailed = next_step_service.with_next_step_tail(
                    output["reply"], output.get("follow_up_question", ""), step, allow=recent_student_text(context, text), user_text=text,
                    track_scope=None if care else context.get("track_scope"),
                )
                footer_step = step

                if tailed != output["reply"]:
                    if tailed.startswith(output["reply"]):
                        yield {"event": "delta", "text": tailed[len(output["reply"]):]}

                    output["reply"] = tailed  # a dropped conflicting step shows in the final message

            if care:
                # No buttons pulling toward plans or careers in a crisis turn, and no facts to save.
                output["facts"] = []
                output["suggested_actions"] = []
                output["quick_replies"] = []
                output["follow_up_question"] = ""
                output["plan_change"] = None
                output["open_career"] = None
                output["careers_mentioned"] = []
            else:
                _attach_career_page(output, context.get("career_page"))
            timer.lap("validate")
    except Exception as exc:
        busy = isinstance(exc, LLMBusy)

        if busy:
            logger.warning("Counselor turn turned away: the model is busy")
        elif care:
            logger.warning("Counselor care turn failed: %s", type(exc).__name__)  # class only: no text
        else:
            logger.exception("Counselor turn failed")

        timer.finish(kind, ok=False)

        if care:
            # Help is built in code, with no model: never leave a student in crisis with only "try again".
            help_text = safety.busy_help() + (("\n\n" + safety.CHECK_IN_SENTENCE) if check_in else "")
            yield {"event": "delta", "text": help_text}

            try:
                saved = message_to_dict(await add_message(student_id, conversation.id, "assistant", help_text, {"care_help": True}))
            except Exception as save_exc:
                logger.warning("Care help wasn't saved: %s", type(save_exc).__name__)
                saved = {"id": None, "role": "assistant", "content": help_text, "metadata": {"care_help": True}, "created_at": None}

            state["answered"] = True  # the help is saved (or tried): a Stop right after must not add a second one
            yield {
                "event": "error",
                "conversation_id": conversation.id,
                "user_message": message_to_dict(user_message),
                "assistant_message": saved,
                "error": help_text,
            }
            return

        yield {
            "event": "error",
            "conversation_id": conversation.id,
            "user_message": message_to_dict(user_message),
            "assistant_message": {
                "id": None,
                "role": "assistant",
                "content": "",
                "metadata": {"error": True},
                "created_at": None,
            },
            "error": BUSY_MESSAGE if busy else "The counselor couldn't answer just now. Please try again.",
        }
        return

    proposed = await add_facts(
        student_id,
        [] if care else output["facts"],
        status="suggested",
        source_type="conversation",
        source_id=conversation.id,
    )

    metadata = {
        "follow_up_question": output["follow_up_question"],
        "quick_replies": output["quick_replies"],
        "career_suggestions": output["career_suggestions"],
        "suggested_actions": output["suggested_actions"],
        "proposed_facts": proposed,
    }

    if output.get("sources"):
        metadata["sources"] = output["sources"]

    if not care:
        # Metadata only: the reply text is never changed. Hints come from sourced glossary entries.
        hints = glossary_service.hints_for(output["reply"])

        if hints:
            metadata["glossary"] = hints

        if stuck:
            metadata["stuck"] = True

    if (output.get("grounding") or {}).get("removed"):
        # Kept so evals and staff can see what was taken out, and why.
        metadata["grounding"] = output["grounding"]

    if output.get("open_career") and not care:
        metadata["open_career"] = output["open_career"]

    if record_changes:
        metadata["record_updates"] = record_changes

    # A change the counselor recommended: one tap to make it (a new version of My Path).
    if output.get("plan_change") and not care and not agent_actions and not record_changes:
        metadata["proposed_change"] = output["plan_change"]

    if agent_actions:
        metadata["agent_actions"] = [item for item in agent_actions if item["kind"] != "ask" and not item.get("hidden")]

        # The page the student asked for opens as soon as the reply arrives.
        navigate = next((item["href"] for item in agent_actions if item.get("navigate")), None)

        if navigate:
            metadata["navigate"] = navigate

        # A "which one?" question gets tappable answers.
        options = [option for item in agent_actions if item["kind"] in ("ask", "change_minor") for option in item.get("options", [])]

        if options:
            metadata["quick_replies"] = options[:4]
            metadata["follow_up_question"] = ""

    if info_request:
        metadata["info_request"] = info_request
        # The form is the answer; generic tap-replies would compete with it.
        metadata["quick_replies"] = []
        metadata["follow_up_question"] = ""

    # College questions get the colleges right in the chat, with chances and scholarships.
    if not care and not info_request and (
        any(item["kind"] == "show_colleges" for item in agent_actions) or info_needs.TOPICS[0][0].search(text)
    ):
        try:
            record = context.get("record") or {}
            majors = target_majors(record, context["profile"])

            if majors:
                metadata["colleges"] = college_match.colleges_for_majors(majors, record, limit=5)
        except Exception:
            logger.exception("College cards failed")

    if "module" in output:
        metadata["module"] = output["module"]

    _cap_extras(metadata)

    # One tap to make a stated goal or a chosen step official; nothing changes until they tap. Never on a care turn.
    if not care and action not in MODULE_ACTIONS and not any(item["kind"] == "set_goal" for item in agent_actions):
        card = confirm_cards.build(
            text, output["reply"], (context.get("profile") or {}).get("career_aspiration", ""), footer_step, allow=recent_student_text(context, text)
        )

        if card:
            metadata["confirm_card"] = card

    # Once per conversation, after a goal or plan exists: one invite for the missing transcript/resume. Never on care.
    if not care and action not in MODULE_ACTIONS and not _has_card(metadata) and not info_request:
        item = await _records_invite(student_id, conversation.id, context)

        if item:
            metadata["records_invite"] = item

    _cap_extras(metadata)
    assistant_message = await add_message(
        student_id,
        conversation.id,
        "assistant",
        output["reply"],
        metadata,
    )
    state["answered"] = True

    if conversation.title == DEFAULT_TITLE:
        await set_title_if_default(
            conversation.id,
            output["title"] or text[:60],
        )

    refreshed = await get_owned_conversation(student_id, conversation.id)
    timer.lap("save")

    # Memory: log what was retrieved, then index this turn. Best effort; a problem here never fails the reply.
    await memory_service.record_recall(student_id, assistant_message.id, context)
    await memory_service.index_turn(student_id, conversation.id, user_message, assistant_message, sensitive=care)

    # Careers the student named that we don't have are looked up and added
    # for everyone, after the reply (never slowing it).
    if output.get("careers_mentioned") and not care:
        career_expansion.ensure_in_background(output["careers_mentioned"])
    timer.finish(kind, ok=True)

    yield {
        "event": "done",
        "conversation_id": conversation.id,
        "conversation_title": refreshed.title,
        "user_message": message_to_dict(user_message),
        "assistant_message": message_to_dict(assistant_message),
    }


def _has_card(metadata: dict) -> bool:
    return bool(metadata.get("colleges") or metadata.get("career_suggestions") or metadata.get("confirm_card") or metadata.get("module"))


async def _records_invite(student_id: str, conversation_id: str, context: dict) -> dict | None:
    """The records invite for this turn, or None. Best effort: a problem here never fails the reply."""

    try:
        profile = context.get("profile") or {}
        record = context.get("record") or {}

        if not records_invite.missing_documents(record):
            return None

        if any((message.metadata_json or {}).get("records_invite") for message in await get_messages(conversation_id)):
            return None

        has_plan = records_invite.has_goal(profile) or await plan_service.latest_plan(student_id) is not None

        return records_invite.invite(profile, record, has_plan=has_plan, chat=True)
    except Exception as exc:  # noqa: BLE001 - best effort
        logger.warning("Records invite skipped: %s", type(exc).__name__)

        return None


def _cap_extras(metadata: dict) -> None:
    """Every chat path: at most 3 quick-reply chips and 1 card (a college card replaces a career card)."""

    if metadata.get("quick_replies"):
        metadata["quick_replies"] = list(metadata["quick_replies"])[:MAX_CHIPS]

    if metadata.get("colleges"):
        metadata["colleges"] = list(metadata["colleges"])[:MAX_CARDS]
        metadata["career_suggestions"] = []
    elif metadata.get("career_suggestions"):
        metadata["career_suggestions"] = list(metadata["career_suggestions"])[:MAX_CARDS]

    # The records invite is a card too: it never sits next to another one.
    if metadata.get("records_invite") and _has_card(metadata):
        metadata.pop("records_invite")


def _lead_sources_with(context: dict, page: dict | None) -> None:
    """The named career's own facts become source S1 for this turn."""

    if not page or not page.get("slug") or page.get("draft"):
        return

    from app.services.context_service import BUDGET_SOURCES, _fit, build_sources, sources_block

    rest = [match for match in context.get("candidates", []) if match["slug"] != page["slug"]]
    context["sources"] = build_sources([{"slug": page["slug"]}, *rest])
    context["sources_text"] = _fit(sources_block(context["sources"]), BUDGET_SOURCES)


def _page_info(outcome: dict | None) -> dict | None:
    if outcome and outcome.get("result") == "unavailable":
        return {"phrase": outcome.get("phrase", ""), "unavailable": True}

    if outcome and outcome.get("result") == "draft" and outcome.get("slug"):
        # A page drafted from web sources, not yet checked: never an official career.
        return {"slug": outcome["slug"], "title": outcome["title"], "created": False, "note": "", "draft": True}

    if not outcome or not outcome.get("slug"):
        return None

    career = career_catalog.get_career(outcome["slug"])

    if career is None:
        return None

    return {
        "slug": career["slug"],
        "title": career["title"],
        "created": outcome.get("result") == "added",
        "note": career.get("official_note", ""),
    }


def _attach_career_page(output: dict, page: dict | None) -> None:
    """The named career leads the cards, with buttons to open it and build a roadmap."""

    if not page or not page.get("slug"):
        return

    if page.get("draft"):
        # A web draft gets a link only: no career card, so it stays out of every recommendation list.
        output["open_career"] = {**page, "href": f"/explore/draft/{page['slug']}"}
        return

    output["open_career"] = page
    cards = [card for card in output.get("career_suggestions", []) if card.get("slug") != page["slug"]]
    career = career_catalog.get_career(page["slug"])
    first = {
        "slug": page["slug"],
        "title": page["title"],
        "family": career["family"],
        "family_label": career_catalog.family_label(career["family"]),
        "why": page.get("note") or career["description"][:200],
        "in_candidates": False,
    }
    output["career_suggestions"] = [first, *cards][:MAX_CAREER_SUGGESTIONS]


def retry_module(action: str | None) -> bool:
    return action in MODULE_ACTIONS


def _scholarship_colleges(context: dict, text: str) -> list[str]:
    """College ids for the lookup: the ones named, else the ones matched to the student's majors (ids only)."""

    named = scholarship_lookup.named_colleges(text)

    if named:
        return named

    try:
        record = context.get("record") or {}
        majors = target_majors(record, context.get("profile") or {})
        cards = college_match.colleges_for_majors(majors, record, limit=7) if majors else []
        known = college_match.scholarships_data()["colleges"]
        matched = [card["id"] for card in cards if card["id"] in known][: scholarship_lookup.MAX_PAGES]
    except Exception:
        matched = []

    # No major matched (a goal like "Process Engineer" may have none): the Florida schools most students ask about.
    return matched or [cid for cid in scholarship_lookup.DEFAULT_COLLEGES if cid in scholarship_lookup._data()["colleges"]][: scholarship_lookup.MAX_PAGES]


async def run_turn(
    student_id: str,
    *,
    conversation_id: str | None,
    text: str,
    action: str | None = None,
    retry: bool = False,
) -> dict:
    """The same turn, returned whole (the non-streaming endpoints)."""

    async for event in run_turn_stream(
        student_id,
        conversation_id=conversation_id,
        text=text,
        action=action,
        retry=retry,
    ):
        if event["event"] in ("done", "error"):
            return {key: value for key, value in event.items() if key != "event"}

    raise LLMError("The counselor turn ended without a reply.")


class CareReplyKept(ValueError):
    """Regenerate was asked for on a care reply, which stays as it is."""


async def drop_last_reply(student_id: str, conversation_id: str) -> None:
    """
    Regenerate step 1: remove the newest assistant reply (and its memory) so run_turn_stream(retry=True)
    answers the student message above it again, through the same path, checks and care decision as any turn.
    404 for another student's conversation; ValueError when the newest message is not a reply.
    """

    await get_owned_conversation(student_id, conversation_id)
    recent = await get_messages(conversation_id, limit=2)

    if not recent or recent[-1].role != "assistant":
        raise ValueError("There is no reply to redo.")

    reply = recent[-1]
    asked = recent[-2].content if len(recent) > 1 and recent[-2].role == "user" else ""

    # Care help is never swapped out: a redo could lose the check-in sentence the first reply carried.
    if (reply.metadata_json or {}).get("care_help") or safety.CHECK_IN_SENTENCE in (reply.content or "") or safety.needs_care(asked):
        raise CareReplyKept("A reply with care help can't be redone.")

    await memory_service.drop_reply(student_id, conversation_id, reply.id)
    await remove_message(student_id, conversation_id, reply.id)


async def _last_message(conversation_id: str) -> Message | None:
    """The newest message, not counting the care help saved after a failed care turn (retry answers the question above it)."""

    for message in reversed(await get_messages(conversation_id, limit=10)):
        if message.role == "assistant" and (message.metadata_json or {}).get("care_help"):
            continue

        return message

    return None


async def _recent_student_texts(conversation_id: str, text: str) -> list[str]:
    """The student's own last few messages in this conversation within the last hour, newest last (text is the newest)."""

    cutoff = datetime.now(UTC) - timedelta(minutes=safety.RECENT_MINUTES)

    try:
        messages = await get_messages(conversation_id, limit=30)
    except Exception as exc:
        logger.warning("Recent messages unavailable for the care check: %s", type(exc).__name__)
        return [text]

    texts = [
        message.content
        for message in messages
        if message.role == "user"
        and (message.created_at is None or (message.created_at if message.created_at.tzinfo else message.created_at.replace(tzinfo=UTC)) >= cutoff)
    ]

    if not texts or texts[-1] != text:
        texts.append(text)

    return texts[-safety.RECENT_MESSAGES:]


# --------------------------------------------------------------- summaries

SUMMARY_KEEP_RECENT = 12
SUMMARY_MIN_BATCH = 6


async def summarize_if_needed(conversation_id: str) -> None:
    """
    Fold turns older than the recent window into the conversation summary.
    Raw messages are kept; the summary only shortens future prompts.
    """

    async with AsyncSessionLocal() as db:
        conversation = await db.get(Conversation, conversation_id)

        if conversation is None:
            return

        messages = (
            await db.execute(
                select(Message)
                .where(
                    Message.conversation_id == conversation_id,
                    Message.id > conversation.summarized_through_message_id,
                )
                .order_by(Message.id.asc())
            )
        ).scalars().all()

        older = messages[:-SUMMARY_KEEP_RECENT]

        if len(older) < SUMMARY_MIN_BATCH:
            return

        transcript = "\n".join(
            f"{message.role}: {message_as_model_text(message)[:1500]}"
            for message in older
        )

        try:
            summary = await background_completion(
                [
                    {
                        "role": "system",
                        "content": (
                            "You keep concise notes on a career counseling "
                            "conversation with a high school student. Update the "
                            "notes with the new turns. Keep: what the student "
                            "said about themselves, careers discussed and their "
                            "reactions, decisions, open questions, and advice "
                            "given. Only record what was actually said. Newer "
                            "information overrides older. At most 180 words, "
                            "plain sentences."
                        ),
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Current notes:\n{conversation.summary or '(none)'}\n\n"
                            f"New turns:\n{transcript}"
                        ),
                    },
                ],
                max_tokens=400,
                temperature=0,
            )
        except LLMError as exc:
            logger.warning("Summary failed for %s: error=%s", conversation_id, type(exc).__name__)
            return

        conversation.summary = summary.strip()
        conversation.summarized_through_message_id = older[-1].id
        # A summary of a chat that held a crisis or distress turn is flagged the same way.
        student_texts = (
            await db.execute(select(Message.content).where(Message.conversation_id == conversation_id, Message.role == "user"))
        ).scalars().all()
        hard = any(safety.needs_care(content or "") for content in student_texts)
        await db.commit()
        student_id, new_summary = conversation.student_id, conversation.summary

    await memory_service.index_summary(student_id, conversation_id, new_summary, sensitive=hard)
