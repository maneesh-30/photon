"""Whisper mode — Photon listening to someone else's meeting, answering only
to your side of it.

Speak mode puts Photon in the room. Whisper mode keeps it out: the client
hears nothing, sees no bot in the participant list where the transcript
comes from a capture they cannot see, and every suggestion lands in a
private thread belonging to ONE workspace member.

Privacy here is a row, not a UI choice. A thread has a `user_id`, and every
read re-checks it against the caller's session (`_thread_for_caller`). The
client is not a workspace member, so there is nothing for them to be shown
even if they found the endpoint.
"""
from __future__ import annotations

import secrets
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import SQLModel, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from app.core.auth import get_current_user
from app.core.workspace import get_current_workspace
from app.database import get_session
from app.models import (
    Meeting,
    User,
    WhisperLine,
    WhisperLineCreate,
    WhisperMessage,
    WhisperMessageRead,
    WhisperRole,
    WhisperSession,
    WhisperSessionRead,
    WhisperSource,
    WhisperStatus,
    WhisperThread,
    Workspace,
)
from app.config import get_settings
from app.services.whisper.engine import answer_in_thread, should_suggest, suggest_for_line
from app.services.whisper.participants import resolve_is_client
from app.services.whisper.providers import (
    BotProviderUnavailable,
    is_configured,
    lines_from_webhook,
    send_bot,
    stop_bot,
)

router = APIRouter()


class WhisperSessionCreate(SQLModel):
    title: Optional[str] = None
    source: WhisperSource = WhisperSource.EXTERNAL
    external_ref: Optional[str] = None
    meeting_slug: Optional[str] = None


class AskRequest(SQLModel):
    question: str


async def _session_for_workspace(session: AsyncSession, session_id: str, workspace: Workspace) -> WhisperSession:
    whisper = await session.get(WhisperSession, session_id)
    # 404 rather than 403 for another tenant's session, same as everywhere
    # else: a 403 confirms the id exists.
    if not whisper or whisper.workspace_id != workspace.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such whisper session")
    return whisper


async def _thread_for_caller(session: AsyncSession, thread_id: str, user: User) -> WhisperThread:
    thread = await session.get(WhisperThread, thread_id)
    if not thread or thread.user_id != user.id:
        # The single check that makes a thread private. Not "is a member of
        # the workspace" — a colleague must not read your thread either.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such thread")
    return thread


@router.post("/sessions", response_model=WhisperSessionRead, status_code=201)
async def create_session(
    payload: WhisperSessionCreate,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
    user: User = Depends(get_current_user),
):
    meeting_id = None
    if payload.meeting_slug:
        from app.services.meeting_slug import normalise

        meeting = (await session.execute(
            select(Meeting).where(Meeting.slug == normalise(payload.meeting_slug))
        )).scalars().first()
        if not meeting or meeting.workspace_id != workspace.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such meeting in this workspace")
        meeting_id = meeting.id

    whisper = WhisperSession(
        workspace_id=workspace.id,
        title=payload.title,
        source=payload.source,
        external_ref=payload.external_ref,
        meeting_id=meeting_id,
        created_by=user.id,
    )
    session.add(whisper)
    await session.commit()
    await session.refresh(whisper)
    return WhisperSessionRead(**whisper.model_dump(), line_count=0)


@router.get("/sessions", response_model=list[WhisperSessionRead])
async def list_sessions(
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    rows = (await session.execute(
        select(WhisperSession)
        .where(WhisperSession.workspace_id == workspace.id)
        .order_by(WhisperSession.created_at.desc())
        .limit(50)
    )).scalars().all()
    counts = dict((await session.execute(
        select(WhisperLine.session_id, func.count(WhisperLine.id)).group_by(WhisperLine.session_id)
    )).all())
    return [WhisperSessionRead(**w.model_dump(), line_count=counts.get(w.id, 0)) for w in rows]


@router.post("/sessions/{session_id}/lines", status_code=201)
async def ingest_line(
    session_id: str,
    payload: WhisperLineCreate,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    """One line of the meeting, from whatever is capturing it.

    Source-agnostic on purpose — a bot vendor's webhook, a browser
    extension, a desktop capture and Photon's own worker all post the same
    shape. That is what stops whisper being coupled to one vendor.
    """
    whisper = await _session_for_workspace(session, session_id, workspace)
    if whisper.status is WhisperStatus.ENDED:
        raise HTTPException(status.HTTP_409_CONFLICT, "this session has ended")

    return await _ingest(session, whisper, payload)


async def _ingest(session: AsyncSession, whisper: WhisperSession, payload: WhisperLineCreate) -> dict:
    """One line in, one suggestion decision. Shared by the authenticated
    endpoint and the vendor webhook so the two can never drift — the whole
    point of source-agnostic ingest is that every path behaves identically
    once the line exists."""
    is_client = payload.is_client
    if is_client is None:
        is_client = await resolve_is_client(session, whisper.workspace_id, payload.speaker_name)

    line = WhisperLine(
        session_id=whisper.id,
        speaker_name=payload.speaker_name,
        text=payload.text,
        is_client=is_client,
    )
    session.add(line)
    await session.commit()
    await session.refresh(line)

    suggested = 0
    if line.is_client and should_suggest(line.text):
        suggested = await suggest_for_line(session, whisper, line)
    return {"id": line.id, "is_client": line.is_client, "suggested_to_threads": suggested}


@router.get("/sessions/{session_id}/lines")
async def list_lines(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    whisper = await _session_for_workspace(session, session_id, workspace)
    rows = (await session.execute(
        select(WhisperLine).where(WhisperLine.session_id == whisper.id).order_by(WhisperLine.created_at)
    )).scalars().all()
    return [
        {"id": r.id, "speaker_name": r.speaker_name, "text": r.text,
         "is_client": r.is_client, "created_at": r.created_at}
        for r in rows
    ]


@router.post("/sessions/{session_id}/end", response_model=WhisperSessionRead)
async def end_session(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    """Ends the LIVE part only. Threads and their messages stay — the whole
    point of a persisted thread is that it outlives the call it came from."""
    whisper = await _session_for_workspace(session, session_id, workspace)
    whisper.status = WhisperStatus.ENDED
    whisper.ended_at = datetime.utcnow()
    session.add(whisper)
    await session.commit()
    await session.refresh(whisper)
    return WhisperSessionRead(**whisper.model_dump(), line_count=0)


@router.get("/sessions/{session_id}/thread")
async def my_thread(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
    user: User = Depends(get_current_user),
):
    """The caller's own thread, created on demand. There is no endpoint that
    returns anyone else's."""
    whisper = await _session_for_workspace(session, session_id, workspace)
    thread = (await session.execute(
        select(WhisperThread).where(
            WhisperThread.session_id == whisper.id, WhisperThread.user_id == user.id
        )
    )).scalars().first()
    if thread is None:
        thread = WhisperThread(session_id=whisper.id, workspace_id=workspace.id, user_id=user.id)
        session.add(thread)
        await session.commit()
        await session.refresh(thread)
    return {"id": thread.id, "session_id": whisper.id, "created_at": thread.created_at}


@router.get("/threads/{thread_id}/messages", response_model=list[WhisperMessageRead])
async def thread_messages(
    thread_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
):
    thread = await _thread_for_caller(session, thread_id, user)
    rows = (await session.execute(
        select(WhisperMessage)
        .where(WhisperMessage.thread_id == thread.id)
        .order_by(WhisperMessage.created_at)
    )).scalars().all()
    return [WhisperMessageRead(**m.model_dump()) for m in rows]


@router.post("/threads/{thread_id}/ask", response_model=WhisperMessageRead)
async def ask_in_thread(
    thread_id: str,
    payload: AskRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
):
    thread = await _thread_for_caller(session, thread_id, user)
    whisper = await session.get(WhisperSession, thread.session_id)
    if not whisper:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such whisper session")
    message = await answer_in_thread(session, whisper, thread, payload.question)
    return WhisperMessageRead(**message.model_dump())


# ── Meeting-bot vendor: dispatch, and the transcript coming back ─────────


def _webhook_url(whisper: WhisperSession) -> str:
    return (
        f"{get_settings().public_base_url}/api/whisper/webhooks/"
        f"{whisper.id}/{whisper.webhook_secret}"
    )


@router.get("/sessions/{session_id}/webhook")
async def webhook_url(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    """Where a capture source should POST this session's transcript.

    Its own endpoint rather than a field on the session listing: the URL
    carries the secret, and a credential that rides along with every list
    response ends up in logs and screenshots.
    """
    whisper = await _session_for_workspace(session, session_id, workspace)
    return {
        "url": _webhook_url(whisper),
        "note": "POST vendor transcript events here, or {speaker_name, text} "
                "directly. is_client is resolved from the speaker name when omitted.",
        "bot_provider_configured": is_configured(),
    }


class BotRequest(SQLModel):
    meeting_url: str
    bot_name: str = "Photon"


@router.post("/sessions/{session_id}/bot")
async def dispatch_bot(
    session_id: str,
    payload: BotRequest,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    """Send a meeting bot into a Meet / Teams / Zoom call.

    Two honest caveats, both returned to the caller rather than buried:
    the bot IS visible in the client's participant list (nothing about a
    vendor bot is silent — that is what desktop capture would be for), and
    the vendor must be able to reach `public_base_url`, which on a localhost
    deployment means a tunnel.
    """
    whisper = await _session_for_workspace(session, session_id, workspace)
    try:
        bot_id = send_bot(payload.meeting_url, _webhook_url(whisper), payload.bot_name)
    except BotProviderUnavailable as exc:
        # 501, not 500: nothing is broken, the capability is simply not
        # configured, and the message says exactly what to do instead.
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, str(exc))
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"the meeting-bot vendor refused: {exc}")

    whisper.source = WhisperSource.BOT
    whisper.external_ref = bot_id
    session.add(whisper)
    await session.commit()
    return {"bot_id": bot_id, "visible_to_participants": True}


@router.post("/sessions/{session_id}/bot/stop")
async def stop_meeting_bot(
    session_id: str,
    session: AsyncSession = Depends(get_session),
    workspace: Workspace = Depends(get_current_workspace),
):
    whisper = await _session_for_workspace(session, session_id, workspace)
    if not whisper.external_ref:
        raise HTTPException(status.HTTP_409_CONFLICT, "no bot is running for this session")
    try:
        stop_bot(whisper.external_ref)
    except BotProviderUnavailable as exc:
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, str(exc))
    return {"stopped": whisper.external_ref}


@router.post("/webhooks/{session_id}/{secret}", status_code=202)
async def transcript_webhook(
    session_id: str,
    secret: str,
    payload: dict,
    session: AsyncSession = Depends(get_session),
):
    """Transcript arriving from outside — a bot vendor, an extension, a capture.

    Unauthenticated by necessity: none of those carry a user session. The
    per-session secret in the path is the credential, compared in constant
    time. It is a bearer token in a URL, with the usual consequence that it
    can end up in an access log, so it is scoped to ONE session and dies
    when that session ends rather than being a standing key.

    Accepts a vendor transcript event OR a plain {speaker_name, text} body,
    because the same URL is the one you hand a hand-rolled capture script.
    """
    whisper = await session.get(WhisperSession, session_id)
    if not whisper or not secrets.compare_digest(secret, whisper.webhook_secret or ""):
        # One 404 for both "no such session" and "wrong secret": distinct
        # answers would turn this into an oracle for valid session ids.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such whisper webhook")
    if whisper.status is WhisperStatus.ENDED:
        raise HTTPException(status.HTTP_409_CONFLICT, "this session has ended")

    if "speaker_name" in payload and "text" in payload:
        incoming = [{"speaker_name": payload["speaker_name"], "text": payload["text"],
                     "is_client": payload.get("is_client")}]
    else:
        incoming = lines_from_webhook(payload)

    results = []
    for item in incoming:
        results.append(await _ingest(session, whisper, WhisperLineCreate(**item)))
    return {"accepted": len(results), "results": results}
