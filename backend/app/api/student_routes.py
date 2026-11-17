"""
Student-owned API. Every route resolves the student from the verified
session identity (see app.core.security); no route accepts a student ID.
"""

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)
from fastapi.responses import FileResponse, Response, StreamingResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field
from sqlalchemy import delete, select

from app.core.database import AsyncSessionLocal
from app.core.llm import BUSY_MESSAGE, LLMBusy, LLMError, chat_json, model_healthy
from app.core.security import current_student_id
from app.db.models import (
    CareerPlan,
    Message,
    ResumeDocument,
    SavedCareer,
    SectionResponse,
    StudentFact,
)
from app.models.progress import (
    ProgressTaskCreate,
    ProgressTaskUpdate,
    ProgressTimelineCreate,
    ProgressTimelineUpdate,
)
from app.services import account_service
from app.services.rate_limit import limited
from app.services import memory_manage
from app.services import career_catalog, career_fit_service, college_cost_service
from app.services import agent, career_expansion, career_web_fallback, field_quiz, greeting, interest_quiz, major_agent, quick_quiz, records_invite, service_hours, student_record
from app.services import conversation_service as conversations
from app.services import document_service as documents
from app.services import plan_service as plans
from app.services import progress_service as progress
from app.services import roadmap_service as roadmaps
from app.services import document_review, pathways, staff_service, text_clean, track_service, tracks
from app.services.context_service import build_context, context_block
from app.services.counselor_service import CareReplyKept, drop_last_reply, run_turn, run_turn_stream, summarize_if_needed
from app.services import glossary_service, next_step_service
from app.services.home_service import home_summary
from app.services.plan_pdf import render_plan_pdf
from app.services.student_service import (
    FACT_CATEGORIES,
    add_facts,
    delete_fact,
    display_name,
    get_profile_dict,
    list_facts,
    save_profile_dict,
    update_fact,
)


logger = logging.getLogger("cie.routes")

router = APIRouter(prefix="/api/v1")

Student = Depends(current_student_id)
FileParam = File(...)  # one shared default, so the upload route has no call in its signature


# ------------------------------------------------------------------ profile


PROFILE_EDITABLE = {
    "name",
    "preferred_name",
    "grade_level",
    "school",
    "country",
    "favorite_subjects",
    "interests",
    "hobbies",
    "skills",
    "strengths",
    "activities",
    "career_aspiration",
    "career_status",
    "academic_goals",
    "learning_style",
    "current_education",
    "additional_context",
    "onboarding_completed",
}


async def _has_history(student_id: str) -> bool:
    """True when the student used the app before onboarding existed."""

    async with AsyncSessionLocal() as db:
        for model in (
            Message,
            SectionResponse,
            CareerPlan,
            StudentFact,
            ResumeDocument,
            SavedCareer,
        ):
            found = await db.scalar(
                select(model.student_id).where(model.student_id == student_id).limit(1)
            )

            if found is not None:
                return True

    return False


@router.get("/me")
async def get_me(student_id: str = Student):
    profile = await get_profile_dict(student_id)

    # Returning students skip the first-visit survey.
    if not profile.get("onboarding_completed") and await _has_history(student_id):
        profile = await save_profile_dict(student_id, {"onboarding_completed": True})

    return {
        "display_name": display_name(profile),
        "profile": profile,
        "track_info": tracks.surface(profile),
        "account": await account_service.email_status(student_id),
        "is_staff": await staff_service.is_staff(student_id),
    }


@router.post("/me/email/verification")
async def resend_verification(student_id: str = Student):
    return await account_service.send_verification(student_id)


@router.put("/me/profile")
async def update_profile(updates: dict[str, Any], student_id: str = Student):
    unknown = set(updates) - PROFILE_EDITABLE

    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"These fields can't be edited: {', '.join(sorted(unknown))}",
        )

    for key, value in updates.items():
        if isinstance(value, list):
            updates[key] = [str(item).strip()[:100] for item in value if str(item).strip()][:30]
        elif isinstance(value, str):
            updates[key] = value.strip()

    if "career_aspiration" in updates and "career_status" not in updates:
        # One goal everywhere: the chat context reads the status too. Clearing the goal (Undo) sets it back to exploring.
        updates["career_status"] = "have_goal" if updates["career_aspiration"] else "exploring"

    profile = await save_profile_dict(student_id, updates)

    if updates.get("career_aspiration"):
        # A goal we don't have yet is looked up and added in the background.
        career_expansion.ensure_in_background([updates["career_aspiration"]])

    return {"display_name": display_name(profile), "profile": profile}


class TrackChoice(BaseModel):
    track: str | None = None  # a track id, or null for "Not chosen yet"


class TrackUndo(BaseModel):
    undo_token: str


@router.put("/me/track")
async def set_my_track(payload: TrackChoice, student_id: str = Student):
    """The student's own NeoCity track (set once, or corrected from Profile). Never set by anything else."""

    return await track_service.set_track(student_id, payload.track)


@router.post("/me/track/undo")
async def undo_my_track(payload: TrackUndo, student_id: str = Student):
    return await track_service.undo_track(student_id, payload.undo_token)


class QuizAnswers(BaseModel):
    activities: dict[str, int]
    tradeoffs: dict[str, str]
    settings: list[str] = []
    subjects: list[str] = []
    training: str = "unsure"


@router.get("/interest-quiz")
async def get_interest_quiz(student_id: str = Student):
    """The RIASEC (Holland code) interest quiz across all careers."""

    profile = await get_profile_dict(student_id)

    return {
        **interest_quiz.questions(),
        "mode": "general",
        "goal": None,
        "result": await _quiz_result(student_id, profile),
        "seed": quick_quiz.seed(profile),
    }


class QuickQuizAnswers(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict, max_length=20)
    auto: list[str] = Field(default_factory=list, max_length=20)


@router.get("/me/quick-quiz")
async def get_quick_quiz(student_id: str = Student):
    """The 2-minute tap quiz: questions defined in code, plus this student's saved result."""

    stored = await quick_quiz.load(student_id)

    return {"questions": quick_quiz.public_questions(), "result": (stored or {}).get("result")}


@router.post("/me/quick-quiz")
async def submit_quick_quiz(payload: QuickQuizAnswers, student_id: str = Student):
    """Three catalog careers with code-built reasons. Never writes interest_scores."""

    return await quick_quiz.submit(student_id, payload.answers, payload.auto)


async def _quiz_result(student_id: str, profile: dict) -> dict | None:
    result = interest_quiz.result_payload(profile)

    if result is not None:
        result["majors"] = await major_agent.with_colleges(student_id, profile.get("major_minor"))

    return result


class AcademicAnswers(BaseModel):
    intended_major: str | None = None
    sat: int | str | None = None
    act: int | str | None = None
    test_plan: str | None = None
    service_hours: int | str | None = None
    paid_hours: int | str | None = None
    interests: str | None = None
    follow_ups: dict[str, str] = {}


@router.get("/me/record")
async def get_record(student_id: str = Student):
    """Everything the agents know from the student's own records: GPA, tests, resume, quiz."""

    profile = await get_profile_dict(student_id)
    record = await student_record.build_record(student_id, profile)

    return {**record, "major_minor": await major_agent.with_colleges(student_id, profile.get("major_minor"))}


@router.put("/me/academic-profile")
async def update_academic_profile(payload: AcademicAnswers, student_id: str = Student):
    before = (await get_profile_dict(student_id)).get("academic_profile") or {}
    await major_agent.save_answers(student_id, payload.model_dump(exclude_none=True))
    after = (await get_profile_dict(student_id)).get("academic_profile") or {}
    changed = {key for key in ("sat", "act", "service_hours", "paid_hours", "intended_major") if before.get(key) != after.get(key)}

    if changed:
        labels = {"sat": "SAT", "act": "ACT", "service_hours": "service hours", "paid_hours": "paid work hours", "intended_major": "major"}
        await agent.on_record_change(student_id, changed, "you updated your " + ", ".join(labels[key] for key in sorted(changed)))

    return await get_record(student_id)


class ServiceEntry(BaseModel):
    hours: float
    place: str = ""
    date: str = ""
    note: str = ""


@router.get("/me/service-hours")
async def get_service_hours(student_id: str = Student):
    """Hours so far, the Bright Futures targets, the log, and places near NeoCity to earn more."""

    return await service_hours.summary(student_id)


@router.post("/me/service-hours")
async def log_service_hours(payload: ServiceEntry, student_id: str = Student):
    try:
        entry = await service_hours.add_entry(student_id, payload.hours, payload.place, payload.date, payload.note)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    latest = await plans.latest_plan(student_id)
    href = f"/plan/{latest['id']}?tab=hours" if latest and latest.get("id") else "/plan"
    await agent.log(student_id, "service_hours", f"Logged {entry['hours']:g} service hours at {entry['place']}", href=href)
    await agent.on_record_change(student_id, {"service_hours"}, f"you logged {entry['hours']:g} service hours")

    return await service_hours.summary(student_id)


@router.delete("/me/service-hours/{entry_id}")
async def delete_service_hours(entry_id: str, student_id: str = Student):
    entry = await service_hours.remove_entry(student_id, entry_id)

    if entry is None:
        raise HTTPException(status_code=404, detail="Entry not found.")

    await agent.on_record_change(student_id, {"service_hours"}, f"you removed {entry['hours']:g} service hours")

    return await service_hours.summary(student_id)


@router.get("/me/greeting")
async def knight_greeting(student_id: str = Student):
    """The knight's cheerful hello when the app opens (cached for a few hours)."""

    latest = await plans.latest_plan(student_id)
    steps = (latest or {}).get("next_three_actions") or []

    return await greeting.greeting(student_id, next_step=steps[0] if steps else "")


@router.get("/me/agent-activity")
async def agent_activity(student_id: str = Student):
    """What the counselor did on its own or is doing now (Home and chat show this)."""

    items = await agent.recent(student_id)
    return {"items": items, "running": any(item["status"] == "running" for item in items)}


@router.get("/me/interest-quiz/follow-ups")
async def quiz_follow_ups(student_id: str = Student):
    return await major_agent.follow_ups(student_id)


@router.post("/me/interest-quiz/majors")
async def quiz_majors(payload: AcademicAnswers, student_id: str = Student):
    """Save the follow-up answers, then suggest majors and minors from everything we know."""

    await major_agent.save_answers(student_id, payload.model_dump(exclude_none=True))

    try:
        await major_agent.recommend(student_id)
    except LLMError:
        raise HTTPException(status_code=503, detail="Your counselor is taking a short break. Your quiz is saved; try the majors again in a few minutes.") from None

    # A plan built before these suggestions gets updated to match them.
    if await agent._has_plan(student_id):
        await agent.queue(student_id, "refresh_plan", "you have new major and minor suggestions from the quiz")

    profile = await get_profile_dict(student_id)
    return await _quiz_result(student_id, profile)


@router.post("/me/interest-quiz")
async def submit_interest_quiz(payload: QuizAnswers, student_id: str = Student):
    scores, details = interest_quiz.score(payload.model_dump())
    profile = await save_profile_dict(
        student_id,
        {
            "interest_scores": scores,
            "interest_quiz": details,
            "interest_quiz_at": interest_quiz.taken_now(),
        },
    )

    return await _quiz_result(student_id, profile)


@router.get("/glossary")
async def get_glossary(term: str = "", student_id: str = Student):
    """Sourced plain-language definitions for the 'what does this mean?' hint. Only entries with a source are returned."""

    if term.strip():
        found = glossary_service.lookup(term)

        if found is None:
            raise HTTPException(status_code=404, detail="I don't have that one yet.")

        return found

    return {"terms": [glossary_service.hint(entry) | {"aliases": entry.get("aliases") or []} for entry in glossary_service.load()]}


@router.get("/me/next-step")
async def get_next_step(student_id: str = Student):
    return await next_step_service.next_steps(student_id)


async def _act_on_step(student_id: str, step_id: str, kind: str) -> dict:
    try:
        return await next_step_service.act(student_id, step_id, kind)
    except LookupError:
        raise HTTPException(status_code=404, detail="That step isn't on your list.") from None


@router.post("/me/next-step/{step_id}/done")
async def next_step_done(step_id: str, student_id: str = Student):
    return await _act_on_step(student_id, step_id, "done")


@router.post("/me/next-step/{step_id}/snooze")
async def next_step_snooze(step_id: str, student_id: str = Student):
    return await _act_on_step(student_id, step_id, "snoozed")


@router.post("/me/next-step/{step_id}/dismiss")
async def next_step_dismiss(step_id: str, student_id: str = Student):
    return await _act_on_step(student_id, step_id, "dismissed")


@router.get("/me/home")
async def get_home(student_id: str = Student):
    return await home_summary(student_id)


# -------------------------------------------------------------------- facts


class FactCreate(BaseModel):
    category: str
    value: str = Field(min_length=1, max_length=300)


class FactUpdate(BaseModel):
    value: str | None = Field(default=None, max_length=300)
    status: str | None = None
    category: str | None = None


class FactIds(BaseModel):
    ids: list[int]


@router.get("/me/facts")
async def get_facts(student_id: str = Student):
    return {
        "facts": await list_facts(student_id, for_review=True),
        "categories": FACT_CATEGORIES,
    }


@router.post("/me/facts")
async def create_fact(payload: FactCreate, student_id: str = Student):
    if payload.category not in FACT_CATEGORIES:
        raise HTTPException(status_code=400, detail="Unknown category.")

    created = await add_facts(
        student_id,
        [{"category": payload.category, "value": payload.value}],
        status="confirmed",
        source_type="student",
        source_id=None,
    )

    if not created:
        raise HTTPException(status_code=409, detail="You already have this saved.")

    return created[0]


@router.patch("/me/facts/{fact_id}")
async def patch_fact(fact_id: int, payload: FactUpdate, student_id: str = Student):
    return await update_fact(
        student_id,
        fact_id,
        value=payload.value,
        status=payload.status,
        category=payload.category,
    )


@router.post("/me/facts/confirm")
async def confirm_facts(payload: FactIds, student_id: str = Student):
    updated = []

    for fact_id in payload.ids[:100]:
        updated.append(await update_fact(student_id, fact_id, status="confirmed"))

    return {"facts": updated}


@router.delete("/me/facts/{fact_id}")
async def remove_fact(fact_id: int, student_id: str = Student):
    await delete_fact(student_id, fact_id)
    return {"status": "deleted"}


# ------------------------------------------------------------------ memory


@router.get("/me/memory")
async def get_memory(
    limit: int = Query(default=50, ge=1, le=200),
    before: str | None = None,
    include_superseded: bool = True,
    student_id: str = Student,
):
    return await memory_manage.list_memory(
        student_id, limit=limit, before=before, include_superseded=include_superseded
    )


@router.get("/me/memory/export")
async def export_memory(student_id: str = Student):
    data = await memory_manage.export_all(student_id)
    return Response(
        content=json.dumps(data, default=str, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="my-counselor-memory.json"'},
    )


@router.get("/me/memory/settings")
async def memory_settings(student_id: str = Student):
    return await memory_manage.get_settings(student_id)


class SharingChoice(BaseModel):
    share_facts_with_staff: bool


@router.post("/me/memory/sharing")
async def memory_sharing(payload: SharingChoice, student_id: str = Student):
    # The student comes from the session only; an extra student_id in the body is ignored.
    return await memory_manage.set_sharing(student_id, payload.share_facts_with_staff)


@router.post("/me/memory/pause")
async def pause_memory(student_id: str = Student):
    return await memory_manage.set_paused(student_id, True)


@router.post("/me/memory/resume")
async def resume_memory(student_id: str = Student):
    return await memory_manage.set_paused(student_id, False)


@router.delete("/me/memory")
async def forget_all_memory(student_id: str = Student):
    return await memory_manage.forget_everything(student_id)


@router.delete("/me/memory/{chunk_id}")
async def forget_memory(chunk_id: int, student_id: str = Student):
    return await memory_manage.forget_one(student_id, chunk_id)


# ------------------------------------------------------------ conversations


class CounselorMessage(BaseModel):
    conversation_id: str | None = None
    text: str = Field(min_length=1, max_length=4000)
    action: str | None = None
    # The page the student is on (the floating counselor sends it).
    page: str | None = Field(default=None, max_length=200)


class RenameConversation(BaseModel):
    title: str = Field(min_length=1, max_length=255)


@router.get("/me/conversations")
async def get_conversations(student_id: str = Student):
    return {"conversations": await conversations.list_conversations(student_id)}


@router.get("/me/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, student_id: str = Student):
    return await conversations.get_conversation_detail(student_id, conversation_id)


@router.patch("/me/conversations/{conversation_id}")
async def rename_conversation(
    conversation_id: str,
    payload: RenameConversation,
    student_id: str = Student,
):
    return await conversations.rename_conversation(student_id, conversation_id, payload.title)


@router.delete("/me/conversations/{conversation_id}")
async def remove_conversation(conversation_id: str, student_id: str = Student):
    await conversations.delete_conversation(student_id, conversation_id)
    return {"status": "deleted"}


@router.post("/me/counselor/messages", dependencies=[limited("chat")])
async def send_counselor_message(
    payload: CounselorMessage,
    background: BackgroundTasks,
    student_id: str = Student,
):
    result = await run_turn(
        student_id,
        conversation_id=payload.conversation_id,
        text=payload.text.strip(),
        action=payload.action,
    )
    background.add_task(summarize_if_needed, result["conversation_id"])
    return result


def _sse(event: dict) -> str:
    name = event["event"]
    data = json.dumps({key: value for key, value in event.items() if key != "event"}, default=str)
    return f"event: {name}\ndata: {data}\n\n"


@router.post("/me/counselor/messages/stream", dependencies=[limited("chat")])
async def stream_counselor_message(payload: CounselorMessage, student_id: str = Student):
    """
    The same turn as POST /me/counselor/messages, as server-sent events:
    start, delta (reply text as it is written), then done or error.
    """

    # Check ownership before the stream starts, so a bad id is a plain 404.
    if payload.conversation_id:
        await conversations.get_owned_conversation(student_id, payload.conversation_id)

    started: dict = {}

    async def events():
        async for event in run_turn_stream(
            student_id,
            conversation_id=payload.conversation_id,
            text=payload.text.strip(),
            action=payload.action,
            page=payload.page,
        ):
            if event["event"] == "start":
                started["conversation_id"] = event["conversation_id"]

            yield _sse(event)

    async def summarize_after():
        if started.get("conversation_id"):
            await summarize_if_needed(started["conversation_id"])

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        background=BackgroundTask(summarize_after),
    )


@router.get("/health/model")
async def model_health(student_id: str = Student):
    """Whether the counselor's model is answering (cached for 15 seconds)."""

    return {"available": await model_healthy()}


@router.post("/me/conversations/{conversation_id}/retry", dependencies=[limited("chat")])
async def retry_counselor_message(
    conversation_id: str,
    background: BackgroundTasks,
    student_id: str = Student,
):
    try:
        result = await run_turn(
            student_id,
            conversation_id=conversation_id,
            text="",
            retry=True,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    background.add_task(summarize_if_needed, conversation_id)
    return result


@router.post("/me/conversations/{conversation_id}/regenerate", dependencies=[limited("chat")])
async def regenerate_counselor_message(conversation_id: str, student_id: str = Student):
    """
    Answer the latest student message again (server-sent events, same events as the stream route).
    The replaced reply is removed first, so it is in no history or memory; the turn itself is the retry path.
    """

    try:
        await drop_last_reply(student_id, conversation_id)
    except CareReplyKept as exc:
        raise HTTPException(status_code=409, detail="This reply has help for how you're feeling, so it stays. You can send a new message anytime.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="The last message isn't a reply, so there is nothing to redo.") from exc

    async def events():
        async for event in run_turn_stream(student_id, conversation_id=conversation_id, text="", retry=True):
            yield _sse(event)

    async def summarize_after():
        await summarize_if_needed(conversation_id)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        background=BackgroundTask(summarize_after),
    )


class ChosenStep(BaseModel):
    message_id: int

    model_config = {"extra": "ignore"}  # a student_id in the body is ignored: the session decides


@router.post("/me/next-step/chosen")
async def choose_next_step(payload: ChosenStep, student_id: str = Student):
    """Make the step a confirm card carried the Home Next Step. The step is read from that message, which must be the student's own."""

    try:
        return await next_step_service.choose(student_id, payload.message_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="I can't find that step.") from None


@router.delete("/me/next-step/chosen")
async def unchoose_next_step(student_id: str = Student):
    return await next_step_service.unchoose(student_id)


@router.get("/me/earlier-answers")
async def get_earlier_answers(student_id: str = Student):
    """Answers saved by the previous section-based interface (read-only)."""

    async with AsyncSessionLocal() as db:
        rows = (
            await db.execute(
                select(SectionResponse)
                .where(SectionResponse.student_id == student_id)
                .order_by(SectionResponse.created_at.desc())
            )
        ).scalars().all()

    return {
        "answers": [
            {
                "id": row.id,
                "section": row.section,
                "prompt": row.prompt,
                "response": row.response_json,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in rows
        ]
    }


# ---------------------------------------------------------------- documents


@router.get("/me/documents")
async def get_documents(student_id: str = Student):
    return {"documents": await documents.list_documents(student_id)}


@router.post("/me/documents", dependencies=[limited("upload")])
async def upload_document(
    background: BackgroundTasks,
    file: UploadFile = FileParam,
    doc_type: str = Form(...),
    student_id: str = Student,
):
    document = await documents.upload_document(student_id, file, doc_type)
    background.add_task(documents.process_document, document["id"])
    return document


@router.post("/me/documents/{document_id}/review")
async def review_document(document_id: int, refresh: bool = False, student_id: str = Student):
    """Suggestions from a transcript or resume, aimed at the student's goal."""

    try:
        return await document_review.review_document(student_id, document_id, refresh=refresh)
    except LLMError:
        raise HTTPException(status_code=503, detail="Suggestions couldn't be made just now. Please try again.") from None


@router.get("/me/documents/{document_id}")
async def get_document(document_id: int, student_id: str = Student):
    record = await documents.get_owned_document(student_id, document_id)
    facts = [
        fact
        for fact in await list_facts(student_id, for_review=True)
        if fact["source_type"] == "document" and fact["source_id"] == str(document_id)
    ]

    return {
        **documents.document_to_dict(record, include_details=True),
        "facts": facts,
    }


@router.get("/me/documents/{document_id}/file")
async def get_document_file(
    document_id: int,
    download: bool = Query(default=False),
    student_id: str = Student,
):
    record = await documents.get_owned_document(student_id, document_id)
    path = Path(record.file_path)

    if not await asyncio.to_thread(path.exists):
        raise HTTPException(status_code=404, detail="The file is missing from storage.")

    return FileResponse(
        path=str(path),
        media_type=record.content_type or "application/octet-stream",
        filename=record.original_filename,
        content_disposition_type="attachment" if download else "inline",
    )


@router.post("/me/documents/{document_id}/process")
async def reprocess_document(
    document_id: int,
    background: BackgroundTasks,
    student_id: str = Student,
):
    document = await documents.mark_for_processing(student_id, document_id)
    background.add_task(documents.process_document, document_id)
    return document


@router.delete("/me/documents/{document_id}")
async def remove_document(document_id: int, student_id: str = Student):
    await documents.delete_document(student_id, document_id)
    return {"status": "deleted"}


# ------------------------------------------------------------------ careers


async def _saved_slugs(student_id: str) -> list[str]:
    async with AsyncSessionLocal() as db:
        return list(
            (
                await db.execute(
                    select(SavedCareer.career_slug)
                    .where(SavedCareer.student_id == student_id)
                    .order_by(SavedCareer.created_at.desc())
                )
            ).scalars().all()
        )


@router.get("/careers/meta")
async def careers_meta(student_id: str = Student):
    catalog = career_catalog.load_catalog()

    return {
        "families": catalog["families"],
        "subjects": career_catalog.all_subjects(),
        "interests": [
            {"key": key, "label": label}
            for key, label in career_catalog.INTEREST_LABELS.items()
        ],
        "source": catalog["source"],
        "count": len(catalog["careers"]),
    }


@router.get("/careers")
async def careers_search(
    q: str = "",
    family: str = "",
    subject: str = "",
    interest: str = "",
    student_id: str = Student,
):
    query = q[:100]
    found = career_catalog.search_careers(query=query, family=family, subject=subject, interest=interest)
    added = None

    # Nothing here for a job title: look it up in the official occupation
    # list and add it to the catalog for everyone, then search again.
    if not found["careers"] and query.strip() and not (family or subject or interest):
        outcome = await career_expansion.ensure_within(query, seconds=20)

        if outcome["result"] in ("added", "alias", "existing"):
            found = career_catalog.search_careers(query=query)
            added = outcome if outcome["result"] == "added" else None

    saved = set(await _saved_slugs(student_id))

    return {
        "careers": [{**career, "saved": career["slug"] in saved} for career in found["careers"]],
        "suggestion": found["suggestion"],
        "added": career_catalog.get_career(added["slug"])["title"] if added else None,
    }


@router.get("/careers/for-me")
async def careers_for_me(student_id: str = Student):
    profile = await get_profile_dict(student_id)
    enriched = dict(profile)

    for fact in await list_facts(student_id):
        if fact["status"] == "confirmed" and fact["category"] in {
            "interests",
            "hobbies",
            "favorite_subjects",
            "activities",
            "strengths",
            "career_interests",
        }:
            key = "interests" if fact["category"] == "career_interests" else fact["category"]
            enriched[key] = list(enriched.get(key) or []) + [fact["value"]]

    saved = set(await _saved_slugs(student_id))
    matches = career_catalog.match_careers(enriched, limit=9)

    # Until the full quiz is done, the quick quiz's 3 matches lead "Picked for you"; a full result replaces them.
    if not profile.get("interest_scores"):
        first = []

        for item in ((profile.get("quick_quiz") or {}).get("result") or {}).get("matches") or []:
            career = career_catalog.get_career(item.get("slug", ""))

            if career:
                first.append({**career_catalog.summary(career), "match_reasons": [], "match_score": 0})

        matches = (first + [m for m in matches if m["slug"] not in {f["slug"] for f in first}])[:9]

    return {
        "careers": [
            {**career, "saved": career["slug"] in saved}
            for career in career_fit_service.for_matches(matches, await career_fit_service.evidence_for(student_id))
        ],
        "has_signals": bool(matches),
    }


@router.get("/careers/compare")
async def careers_compare(slugs: str, student_id: str = Student):
    selected = []

    for slug in slugs.split(",")[:3]:
        career = career_catalog.get_career(slug.strip())

        if career:
            selected.append(
                {**career, **career_catalog.sourced_numbers(career["slug"]), "family_label": career_catalog.family_label(career["family"])}
            )

    return {"careers": selected}


@router.get("/careers/draft/{slug}")
async def career_draft(slug: str, student_id: str = Student):
    """A page drafted from web sources, labeled and cited. 404 once staff reject it or approve it."""

    page = career_web_fallback.public_draft(slug)

    if page is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    return page


@router.get("/careers/{slug}")
async def career_detail(slug: str, student_id: str = Student):
    career = career_catalog.get_career(slug)

    if career is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    related = [
        career_catalog.summary(item)
        for related_slug in career["related"]
        if (item := career_catalog.get_career(related_slug))
    ]

    return {
        **career,
        "family_label": career_catalog.family_label(career["family"]),
        "related_careers": related,
        "saved": slug in await _saved_slugs(student_id),
        "source": career_catalog.load_catalog()["source"],
        "facts": career_catalog.career_facts(slug),
        "fit": career_fit_service.reasons_for(career, await career_fit_service.evidence_for(student_id)),
    }


INSIGHTS_SCHEMA = {
    "type": "object",
    "properties": {
        # Limits are roomy on purpose: a tight limit cuts a sentence in half
        # and the model carries it on into the next item. Length is enforced
        # by the prompt and by text_clean afterward.
        "day_to_day": {"type": "string", "maxLength": 900},
        "connection_to_you": {"type": "string", "maxLength": 900},
        "beginner_experiences": {"type": "array", "items": {"type": "string", "maxLength": 320}, "minItems": 2, "maxItems": 4},
        "alternative_routes": {"type": "array", "items": {"type": "string", "maxLength": 320}, "minItems": 1, "maxItems": 3},
        "questions_to_consider": {"type": "array", "items": {"type": "string", "maxLength": 240}, "minItems": 2, "maxItems": 4},
    },
    "required": [
        "day_to_day",
        "connection_to_you",
        "beginner_experiences",
        "alternative_routes",
        "questions_to_consider",
    ],
}

INSIGHTS_PROMPT = """You help a high school student understand one career. Write for a 9th grader: warm, plain words, short sentences.

Rules:
- Use the O*NET facts provided for what the job involves. Do not invent salaries, statistics, program names, or admission requirements.
- connection_to_you: 2 to 4 sentences linking this career to specific things in the student's own record below: classes or grades from their transcript, activities or skills from their resume, things they said in past chats, their interest quiz results, and facts in their profile. Mention where each detail comes from in a natural way ("Your transcript shows...", "You told me...", "Your quiz results..."). Use only details that appear below; never invent any. If little is known, say what they could notice about themselves instead. Never say they are or aren't suited for it.
- beginner_experiences: things a high school student can realistically do (clubs, electives, free online courses, volunteering, job shadowing, personal projects). Build on classes or activities they already have when you can.
- alternative_routes: other careers from the Related careers list (only those), or other routes into this same career, each with a short reason.
- questions_to_consider: questions for the student to ask themselves.
- Every list item is ONE complete sentence of at most 30 words. Write fewer items rather than padding.
- Use the student's name at most once in the whole answer.
- Plain text only: no Markdown, no asterisks, no field names, no underscores.

"""

# Extra words for retrieval, so resume and transcript passages are pulled in
# alongside the career title.
INSIGHTS_QUERY_WORDS = "transcript resume courses grades classes activities skills interests"


def _related_for_student(career: dict, profile: dict) -> list[str]:
    """
    Related careers for "Other ways in". With a goal, stay inside its field
    so a future software engineer isn't pointed to biomedical engineering.
    """

    anchor = field_quiz.anchor_for(profile)

    if not anchor:
        return career["related"]

    field = field_quiz.goal_field_slugs(anchor)

    if career["slug"] not in field:
        return career["related"]

    titles = [
        item["title"]
        for slug in sorted(field - {career["slug"]})
        if (item := career_catalog.get_career(slug))
    ]

    return titles or career["related"]


@router.get("/careers/{slug}/quick-path")
async def career_quick_path(slug: str, student_id: str = Student):
    """The career in 30 seconds, from official data only (no AI, instant)."""

    found = await pathways.quick_path(slug)

    if found is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    return found


@router.post("/careers/{slug}/insights")
async def career_insights(slug: str, student_id: str = Student):
    career = career_catalog.get_career(slug)

    if career is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    context = await build_context(student_id, None, f"{career['title']} {INSIGHTS_QUERY_WORDS}")

    facts_block = (
        f"Career: {career['title']}\n"
        f"Description: {career['description']}\n"
        f"Typical tasks: {'; '.join(career['tasks'])}\n"
        f"Important knowledge: {', '.join(career['knowledge'])}\n"
        f"Skills: {', '.join(career['skills'])}\n"
        f"Typical preparation: {career['preparation']}. {career['education_summary']}\n"
        f"Related careers: {', '.join(_related_for_student(career, context['profile']))}"
    )

    try:
        insights = await chat_json(
            [
                {
                    "role": "system",
                    "content": INSIGHTS_PROMPT + context_block(context),
                },
                {"role": "user", "content": facts_block},
            ],
            schema=INSIGHTS_SCHEMA,
            schema_name="career_insights",
            max_tokens=1200,
            temperature=0.4,
        )
    except LLMError:
        raise HTTPException(
            status_code=503,
            detail="The counselor couldn't put this together right now. Please try again.",
        ) from None

    return {
        "day_to_day": text_clean.clean_paragraph(insights.get("day_to_day", "")),
        "connection_to_you": text_clean.clean_paragraph(insights.get("connection_to_you", "")),
        "beginner_experiences": text_clean.clean_items(insights.get("beginner_experiences"), 4),
        "alternative_routes": text_clean.clean_items(insights.get("alternative_routes"), 3),
        "questions_to_consider": text_clean.clean_items(insights.get("questions_to_consider"), 4),
    }


@router.get("/careers/{slug}/roadmap")
async def get_career_roadmap(slug: str, student_id: str = Student):
    return await roadmaps.get_roadmap(student_id, slug)


@router.post("/careers/{slug}/roadmap")
async def create_career_roadmap(slug: str, student_id: str = Student):
    try:
        return await roadmaps.generate_roadmap(student_id, slug)
    except LLMError as exc:
        raise HTTPException(
            status_code=503,
            detail=BUSY_MESSAGE if isinstance(exc, LLMBusy) else "Your roadmap couldn't be created just now. Please try again in a moment.",
        ) from exc


@router.post("/careers/{slug}/roadmap/track")
async def track_career_roadmap(slug: str, student_id: str = Student):
    return await roadmaps.track_roadmap(student_id, slug)


# --- Living roadmap: progress and refresh (student-scoped) ---
@router.post("/careers/{slug}/roadmap/steps/{key}/done")
async def roadmap_step_done(slug: str, key: str, student_id: str = Student):
    return await roadmaps.set_step_done(student_id, slug, key, True)


@router.post("/careers/{slug}/roadmap/steps/{key}/undo")
async def roadmap_step_undo(slug: str, key: str, student_id: str = Student):
    return await roadmaps.set_step_done(student_id, slug, key, False)


@router.post("/careers/{slug}/roadmap/refresh")
async def refresh_career_roadmap(slug: str, student_id: str = Student):
    return await roadmaps.refresh_roadmap(student_id, slug)


@router.get("/me/saved-careers")
async def get_saved_careers(student_id: str = Student):
    careers = []

    for slug in await _saved_slugs(student_id):
        career = career_catalog.get_career(slug)

        if career:
            careers.append({**career_catalog.summary(career), "saved": True})

    return {"careers": careers}


@router.put("/me/saved-careers/{slug}")
async def save_career(slug: str, student_id: str = Student):
    if career_catalog.get_career(slug) is None:
        raise HTTPException(status_code=404, detail="Career not found.")

    if slug not in await _saved_slugs(student_id):
        async with AsyncSessionLocal() as db:
            db.add(SavedCareer(student_id=student_id, career_slug=slug))
            await db.commit()

    return {"slug": slug, "saved": True, "next_action": career_fit_service.next_action(career_catalog.get_career(slug))}


@router.delete("/me/saved-careers/{slug}")
async def unsave_career(slug: str, student_id: str = Student):
    async with AsyncSessionLocal() as db:
        await db.execute(
            delete(SavedCareer).where(
                SavedCareer.student_id == student_id,
                SavedCareer.career_slug == slug,
            )
        )
        await db.commit()

    return {"slug": slug, "saved": False}


# ------------------------------------------------------- college cost compare


@router.get("/me/colleges/compare")
async def colleges_compare(ids: str, student_id: str = Student):
    """Yearly cost, scholarships that may fit and deadlines for up to three colleges."""

    profile = await get_profile_dict(student_id)
    record = await student_record.build_record(student_id, profile)
    return college_cost_service.compare(ids.split(","), record)


# -------------------------------------------------------------------- plans


class PlanGenerate(BaseModel):
    career_goal: str = Field(default="", max_length=200)
    instruction: str = Field(default="", max_length=1000)


class PlanRevise(BaseModel):
    instruction: str = Field(default="", max_length=1000)
    career_goal: str = Field(default="", max_length=200)


def _plan_error(exc: Exception | None = None) -> HTTPException:
    """503 with the same friendly busy line as chat when the model is just full."""
    return HTTPException(
        status_code=503,
        detail=BUSY_MESSAGE if isinstance(exc, LLMBusy) else "Your plan couldn't be created just now. Please try again in a moment.",
    )


@router.get("/me/plans")
async def get_plans(student_id: str = Student):
    return {"plans": await plans.list_plans(student_id)}


@router.post("/me/plans", dependencies=[limited("plan")])
async def create_plan(payload: PlanGenerate, student_id: str = Student):
    # Care first: no model call and no plan change.
    if (reply := plans.care_reply(payload.instruction, payload.career_goal)) is not None:
        return {"care": {"reply": reply}}

    try:
        return await plans.generate_plan(
            student_id,
            career_goal=payload.career_goal,
            instruction=payload.instruction,
        )
    except LLMError as exc:
        raise _plan_error(exc) from exc


@router.post("/me/plans/stream", dependencies=[limited("plan")])
async def create_plan_stream(payload: PlanGenerate, student_id: str = Student):
    """
    The same as POST /me/plans, as server-sent events: progress lines while
    the plan is built (what the counselor is checking), then done or error.
    """

    if (reply := plans.care_reply(payload.instruction, payload.career_goal)) is not None:
        async def care_events():
            yield _sse({"event": "care", "reply": reply})

        return StreamingResponse(care_events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    queue: asyncio.Queue = asyncio.Queue()

    async def build():
        plans.progress_reporter.set(lambda text: queue.put_nowait({"event": "progress", "text": text}))

        try:
            plan = await plans.generate_plan(student_id, career_goal=payload.career_goal, instruction=payload.instruction)
            await queue.put({"event": "done", "plan": plan})
        except LLMError as exc:
            await queue.put({"event": "error", "message": _plan_error(exc).detail})
        except Exception:
            logger.exception("Plan stream failed")
            await queue.put({"event": "error", "message": _plan_error().detail})

    async def events():
        task = asyncio.create_task(build())

        try:
            while True:
                event = await queue.get()
                yield _sse(event)

                if event["event"] in ("done", "error"):
                    break
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/me/plans/{plan_id}")
async def get_plan(plan_id: str, student_id: str = Student):
    detail = await plans.get_plan_detail(student_id, plan_id)
    profile = await get_profile_dict(student_id)
    pathway = (detail.get("content") or {}).get("pathway")

    # Steps link to the real programs they name.
    if detail.get("content"):
        plans.relink_opportunities(detail["content"])
        plans.replace_counselor_referrals(detail["content"], tracks.scope(profile))

    plans.apply_track(detail.get("content") or {}, profile)
    detail["track"] = tracks.surface(profile)
    record = await student_record.build_record(student_id, profile)

    # Chances and Bright Futures follow today's record (new scores, a new transcript).
    if pathway:
        plans.fit_pathway(pathway, record)

    # This week's step is Home's Next Step, from the same source, never a second ranking.
    detail["week_step"] = (await next_step_service.next_steps(student_id, record_shown=False, profile=profile, record=record))["primary"]
    detail["records_invite"] = records_invite.public(records_invite.invite(profile, record, has_plan=True, chat=False))

    return detail


@router.patch("/me/plans/{plan_id}")
async def patch_plan(plan_id: str, updates: dict[str, Any], student_id: str = Student):
    return await plans.update_plan(student_id, plan_id, updates)


@router.post("/me/plans/{plan_id}/revise", dependencies=[limited("plan")])
async def revise_plan(plan_id: str, payload: PlanRevise, student_id: str = Student):
    if (reply := plans.care_reply(payload.instruction, payload.career_goal)) is not None:
        return {"care": {"reply": reply}}

    if not payload.instruction.strip() and not payload.career_goal.strip():
        raise HTTPException(status_code=400, detail="Tell the counselor what to change.")

    try:
        return await plans.revise_plan(
            student_id,
            plan_id,
            instruction=payload.instruction,
            career_goal=payload.career_goal,
        )
    except LLMError as exc:
        raise _plan_error(exc) from exc


@router.post("/me/plans/{plan_id}/save")
async def save_plan(plan_id: str, student_id: str = Student):
    return await plans.save_plan(student_id, plan_id)


@router.delete("/me/plans/{plan_id}")
async def remove_plan(plan_id: str, student_id: str = Student):
    await plans.delete_plan(student_id, plan_id)
    return {"status": "deleted"}


@router.get("/me/plans/{plan_id}/pdf")
async def plan_pdf(plan_id: str, student_id: str = Student):
    plan = await plans.get_plan_detail(student_id, plan_id)
    profile = await get_profile_dict(student_id)

    pdf = render_plan_pdf(
        plan,
        str(profile.get("preferred_name") or profile.get("name") or ""),
        plan["task_status"],
    )

    filename = "neocity-career-plan.pdf"

    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ----------------------------------------------------------------- progress


@router.get("/me/progress")
async def get_progress(student_id: str = Student):
    return await progress.get_progress_board(student_id)


@router.post("/me/progress/timelines")
async def create_timeline(payload: ProgressTimelineCreate, student_id: str = Student):
    return await progress.create_progress_timeline(student_id=student_id, payload=payload)


@router.put("/me/progress/timelines/{timeline_id}")
async def update_timeline(
    timeline_id: int,
    payload: ProgressTimelineUpdate,
    student_id: str = Student,
):
    return await progress.update_progress_timeline(
        student_id=student_id,
        timeline_id=timeline_id,
        payload=payload,
    )


@router.delete("/me/progress/timelines/{timeline_id}")
async def delete_timeline(timeline_id: int, student_id: str = Student):
    return await progress.delete_progress_timeline(student_id=student_id, timeline_id=timeline_id)


@router.post("/me/progress/timelines/{timeline_id}/tasks")
async def create_task(
    timeline_id: int,
    payload: ProgressTaskCreate,
    student_id: str = Student,
):
    return await progress.create_progress_task(
        student_id=student_id,
        timeline_id=timeline_id,
        payload=payload,
    )


@router.put("/me/progress/tasks/{task_id}")
async def update_task(task_id: int, payload: ProgressTaskUpdate, student_id: str = Student):
    return await progress.update_progress_task(
        student_id=student_id,
        task_id=task_id,
        payload=payload,
    )


@router.delete("/me/progress/tasks/{task_id}")
async def delete_task(task_id: int, student_id: str = Student):
    return await progress.delete_progress_task(student_id=student_id, task_id=task_id)
