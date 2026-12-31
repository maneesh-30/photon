"""How the worker proves to the server that it is ours.

Must match `server/app/core/worker_key.py`.
"""
import hashlib
import hmac
import os


def worker_headers(slug: str) -> dict[str, str]:
    secret = os.environ.get("LIVEKIT_API_SECRET", "")
    key = hmac.new(secret.encode(), f"photon-worker:{slug}".encode(), hashlib.sha256).hexdigest()
    return {"X-Worker-Key": key}
