"""
School counselor dashboard API. Every route requires a verified staff
email (see app.services.staff_service).
"""

from fastapi import APIRouter, Depends, HTTPException

from app.services import escalation_service, staff_service


router = APIRouter(prefix="/api/v1/staff")

Staff = Depends(staff_service.current_staff_id)


@router.get("/students")
async def staff_students(staff_id: str = Staff):
    return {"students": await staff_service.list_students()}


@router.get("/students/{student_id}")
async def staff_student(student_id: str, staff_id: str = Staff):
    return await staff_service.student_detail(staff_id, student_id)


@router.get("/check-ins")
async def staff_check_ins(staff_id: str = Staff):
    """Open check-in notices: name, id, time and a fixed sentence. Never chat content."""

    return await escalation_service.list_check_ins()


@router.post("/check-ins/{notice_id}/acknowledge")
async def staff_acknowledge_check_in(notice_id: int, staff_id: str = Staff):
    result = await escalation_service.acknowledge(notice_id)

    if result is None:
        raise HTTPException(status_code=404, detail="That check-in was not found.")

    return result
