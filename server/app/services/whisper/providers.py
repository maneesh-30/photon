"""Getting a transcript out of a meeting we don't own.

Three ways in, one shape out — every one of them ends up POSTing lines to
`/api/whisper/sessions/{id}/lines`, which is what keeps whisper from being
welded to a single vendor.

  PHOTON    Photon's own call. Already transcribes every turn, so this needs
            nothing external and works today (routers/meetings.py feeds it).
  EXTERNAL  Anything else POSTing lines: a browser extension, a desktop
            capture, a vendor webhook you wire up yourself.
  BOT       A meeting-bot vendor joins Meet / Teams / Zoom on our behalf and
            streams the transcript back.

Only the third needs an account, and it is the honest reason Section D's
first item cannot be finished here: joining Zoom or Teams means either a
vendor (Recall.ai and friends) or per-platform SDKs and an approved app, and
a webhook URL the vendor can reach — this deployment binds to localhost.

The adapter below is written against Recall.ai's documented API because it
is the one that covers all three platforms with one integration. It is
UNVERIFIED — there is no key on this box — so it fails loudly rather than
pretending, and nothing else in whisper depends on it.
"""
from __future__ import annotations

import httpx
import structlog

from app.config import get_settings

log = structlog.get_logger()

_TIMEOUT = 30.0


class BotProviderUnavailable(RuntimeError):
    """No bot vendor is configured. Raised rather than returning a fake id:
    a session that silently never receives a transcript looks exactly like a
    meeting where nobody spoke."""


def is_configured() -> bool:
    return bool(getattr(get_settings(), "recall_api_key", ""))


def _headers() -> dict:
    settings = get_settings()
    return {
        "Authorization": f"Token {settings.recall_api_key}",
        "Content-Type": "application/json",
    }


def send_bot(meeting_url: str, webhook_url: str, bot_name: str = "Photon") -> str:
    """Ask the vendor to join `meeting_url` and stream transcript to us.

    Returns the vendor's bot id, which becomes the session's `external_ref`.

    `bot_name` is what the client sees in the participant list — which is
    the honest limit of this path: a bot that joins a Meet call IS visible
    to everyone in it. "No bot visible in the client's meeting" (Section D's
    desktop-capture item) cannot be done this way at all; it needs capture
    on the rep's own machine, i.e. a native app this repo does not have.
    """
    settings = get_settings()
    if not is_configured():
        raise BotProviderUnavailable(
            "no meeting-bot vendor configured — set RECALL_API_KEY, or POST transcript "
            "lines directly to /api/whisper/sessions/{id}/lines"
        )
    body = {
        "meeting_url": meeting_url,
        "bot_name": bot_name,
        # Real-time, not the post-call artefact: a suggestion that arrives
        # after the call is a meeting summary, not a whisper.
        "recording_config": {
            "transcript": {"provider": {"meeting_captions": {}}},
            "realtime_endpoints": [
                {"type": "webhook", "url": webhook_url, "events": ["transcript.data"]}
            ],
        },
    }
    response = httpx.post(
        f"{settings.recall_api_base}/api/v1/bot/", headers=_headers(), json=body, timeout=_TIMEOUT
    )
    response.raise_for_status()
    bot_id = response.json().get("id")
    log.info("whisper.bot_dispatched", bot_id=bot_id, meeting_url=meeting_url)
    return bot_id


def stop_bot(bot_id: str) -> None:
    if not is_configured():
        raise BotProviderUnavailable("no meeting-bot vendor configured")
    settings = get_settings()
    response = httpx.post(
        f"{settings.recall_api_base}/api/v1/bot/{bot_id}/leave_call/",
        headers=_headers(),
        timeout=_TIMEOUT,
    )
    response.raise_for_status()
    log.info("whisper.bot_stopped", bot_id=bot_id)


def lines_from_webhook(payload: dict) -> list[dict]:
    """Flatten a vendor transcript webhook into our own line shape.

    Kept as a pure function precisely because the live path cannot be tested
    here: the parsing is the part that will be wrong, and it can be checked
    against a recorded payload with no account at all.

    `is_client` is None whenever the vendor gives no reliable signal, which
    hands the decision to whisper/participants.py to resolve from the speaker
    name against the workspace's members. An explicit False here would LOOK
    like the cautious choice and is in fact the broken one: most vendors send
    no host/external flag at all, so every participant would come back as
    "us" and a Meet call would fire zero suggestions — silently, with the
    transcript flowing perfectly. Observed exactly that on the first live
    webhook run.
    """
    data = payload.get("data") or {}
    words = data.get("words") or data.get("transcript") or []
    participant = data.get("participant") or {}
    text = " ".join(w.get("text", "") for w in words).strip() if isinstance(words, list) else str(words)
    if not text:
        return []
    is_client = None
    if participant.get("extra_data", {}).get("external") is not None:
        is_client = bool(participant["extra_data"]["external"])
    elif participant.get("is_host") is True:
        # A host is running the meeting; on a call we booked that is us.
        # Absence of the flag says nothing, so it stays None.
        is_client = False
    return [{
        "speaker_name": participant.get("name") or "Unknown",
        "text": text,
        "is_client": is_client,
    }]
