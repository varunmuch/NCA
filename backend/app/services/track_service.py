"""
Setting the student's NeoCity track. Only the student does this, through PUT /me/track (or Undo):
no model output, chat action, memory fact, document or quiz ever sets or changes it.

Undo tokens are kept in this process for a day. A restart forgets them, which only means Undo
isn't offered any more; the student can still correct the track from Profile.
"""

import secrets
import time

from fastapi import HTTPException

from app.services import tracks
from app.services.student_service import get_profile_dict, save_profile_dict

UNDO_SECONDS = 24 * 60 * 60
MAX_TOKENS = 2000
_undo: dict[str, tuple[str, str | None, float]] = {}


def _remember(student_id: str, previous: str | None) -> str:
    now = time.time()

    for key in [key for key, (_, _, at) in _undo.items() if now - at > UNDO_SECONDS]:
        _undo.pop(key, None)

    while len(_undo) >= MAX_TOKENS:
        _undo.pop(next(iter(_undo)))

    token = secrets.token_urlsafe(16)
    _undo[token] = (student_id, previous, now)

    return token


def _summary(track_id: str | None) -> str:
    track = tracks.get(track_id)

    return f"You're in {track['name']}." if track else "Your track is cleared. You can choose it any time."


async def set_track(student_id: str, value: str | None) -> dict:
    if not tracks.approved():
        raise HTTPException(status_code=409, detail="Tracks aren't set up yet.")

    track_id = tracks.resolve_id(value) if value else None

    if value and not track_id:
        raise HTTPException(status_code=400, detail="Pick one of the tracks on the list.")

    profile = await get_profile_dict(student_id)
    previous = tracks.resolve_id(profile.get("track"))
    await save_profile_dict(student_id, {"track": track_id})
    token = _remember(student_id, previous)
    track = tracks.get(track_id)

    return {"ok": True, "summary": _summary(track_id), "data": {"track": track_id, "name": track["name"] if track else ""}, "undo_token": token}


async def undo_track(student_id: str, token: str) -> dict:
    entry = _undo.get(token or "")

    # A token only works for the student it was made for.
    if not entry or entry[0] != student_id or time.time() - entry[2] > UNDO_SECONDS:
        raise HTTPException(status_code=404, detail="That change can't be undone any more.")

    _undo.pop(token, None)
    await save_profile_dict(student_id, {"track": entry[1]})
    track = tracks.get(entry[1])

    return {"ok": True, "summary": "Put back the way it was.", "data": {"track": entry[1], "name": track["name"] if track else ""}}
