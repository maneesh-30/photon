"""Proof that a request comes from our voice worker.

The worker has no user to sign in as, and everybody on a call knows its code. So
it sends a key made from the LiveKit secret, which both programs already hold.
The key fits one call only. `call-agent/worker_key.py` makes the same one.
"""
from __future__ import annotations

import hashlib
import hmac
from typing import Optional

import structlog
from fastapi import Header, HTTPException

from app.config import get_settings
from app.services.meeting_slug import normalise

log = structlog.get_logger()


def worker_key(secret: str, slug: str) -> str:
    return hmac.new(secret.encode(), f"photon-worker:{slug}".encode(), hashlib.sha256).hexdigest()


def require_worker(slug: str, x_worker_key: Optional[str] = Header(default=None)) -> None:
    settings = get_settings()
    if not settings.livekit_api_secret:
        if settings.app_env == "production":
            raise HTTPException(status_code=503, detail="LIVEKIT_API_SECRET is not set on the server")
        log.warning("worker_key.not_checked", fix="set LIVEKIT_API_SECRET in server/.env")
        return
    expected = worker_key(settings.livekit_api_secret, normalise(slug))
    if not hmac.compare_digest(expected.encode(), (x_worker_key or "").encode()):
        raise HTTPException(status_code=401, detail="Only Photon's voice worker can do this")
