"""The call summary: only what was said and cited, and only for members."""
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest

from app.config import get_settings
from app.core.worker_key import worker_key
from app.services.call_summary import build_summary

API = "http://localhost:8000"
START = datetime(2026, 12, 31, 15, 0)
MEETING = SimpleNamespace(slug="abcd-efgh", title=None, created_at=START)


def _line(minute, role, name, text, details=None):
    return SimpleNamespace(role=role, speaker_name=name, text=text, details=details,
                           created_at=START + timedelta(minutes=minute))


def _details(question, answer="Three times [ev_aa, ev_bb].", answered=True):
    return {"question": question, "answer": answer, "answered": answered,
            "sources": [{"source_type": "code", "locator": "app/webhooks.py:L16-L20"}] if answered else []}


def test_answers_carry_their_sources_and_follow_ups_are_separate():
    summary = build_summary(MEETING, [
        _line(0, "human", "Maya", "hello"),
        _line(0, "agent", "Photon", "Hi, how can I help?"),
        _line(1, "human", "Maya", "how many retries?"),
        _line(2, "agent", "Photon", "Three times.", _details("how many retries?")),
        _line(3, "human", "Sam", "what is the wifi password?"),
        _line(4, "agent", "Photon", "I can't find that.",
              _details("what is the wifi password?", "I can't find that.", answered=False)),
    ])
    assert [i["question"] for i in summary["items"]] == ["how many retries?", "what is the wifi password?"]
    assert summary["items"][0]["answer"] == "Three times."  # no citation markers
    assert summary["people"] == ["Maya", "Sam"] and summary["minutes"] == 4
    answered, follow_up = summary["markdown"].split("## To follow up")
    assert "app/webhooks.py:L16-L20" in answered and "wifi" in follow_up


def test_the_asker_is_found_when_someone_talks_in_between():
    summary = build_summary(MEETING, [
        _line(0, "human", "Maya", "Photon, how many retries?"),
        _line(0, "human", "Sam", "one second, my phone"),
        _line(1, "agent", "Photon", "Three times.", _details("how many retries?")),
    ])
    assert summary["items"][0]["asked_by"] == "Maya"


def test_calls_from_before_sources_were_saved_still_work():
    summary = build_summary(MEETING, [
        _line(0, "human", "user:123", "why do the webhooks stop retrying?"),
        _line(1, "agent", "Photon", "They stop after three tries."),
        _line(2, "human", "user:123", "okay"),
    ])
    assert len(summary["items"]) == 1
    assert summary["items"][0]["answer"] == "They stop after three tries."
    assert summary["people"] == ["Guest"]  # never an internal id


def test_a_silent_call_says_so():
    assert "No questions" in build_summary(MEETING, [])["markdown"]


# ── Over HTTP ────────────────────────────────────────────────────────────


def _api_up() -> bool:
    try:
        return httpx.get(f"{API}/health", timeout=3).status_code == 200
    except Exception:
        return False


@pytest.mark.skipif(not _api_up(), reason="brain-api not running on :8000")
def test_only_members_can_read_it():
    stamp = time.time_ns()
    with httpx.Client(base_url=API, timeout=30) as http:
        def sign_up(name):
            user = {"email": f"{name}{stamp}@example.test", "password": "hunter2hunter2"}
            assert http.post("/api/auth/signup", json=user).status_code == 201
            login = http.post("/api/auth/login", data={"username": user["email"], "password": user["password"]})
            return {"Authorization": f"Bearer {login.json()['access_token']}"}

        member, stranger = sign_up("summary-a"), sign_up("summary-b")
        doc = http.post("/api/custom-docs", headers=member,
                        data={"title": "Retries", "text": "Webhooks retry three times."})
        assert doc.status_code < 300, doc.text
        for _ in range(20):
            call = http.post("/api/meetings", headers=member, json={"title": "Summary test"})
            if call.status_code == 201:
                break
            time.sleep(1)
        assert call.status_code == 201, call.text
        slug = call.json()["slug"]

        secret = get_settings().livekit_api_secret
        worker = {"X-Worker-Key": worker_key(secret, slug)}

        assert http.get("/api/meetings?spoken=true", headers=member).json() == []
        for line in (
            {"role": "human", "speaker_name": "Maya", "text": "how many retries?"},
            {"role": "agent", "speaker_name": "Photon", "text": "Three.",
             "details": _details("how many retries?")},
        ):
            sent = http.post(f"/api/meetings/{slug}/transcript", json=line, headers=worker)
            assert sent.status_code == 201
        if secret:  # the code alone is not enough
            assert http.post(f"/api/meetings/{slug}/transcript", json=line).status_code == 401
            assert http.get(f"/api/meetings/{slug}/call-config").status_code == 401

        summary = http.get(f"/api/meetings/{slug}/summary", headers=member).json()
        assert summary["title"] == "Summary test"
        assert summary["items"][0]["sources"][0]["locator"] == "app/webhooks.py:L16-L20"
        assert [m["slug"] for m in http.get("/api/meetings?spoken=true", headers=member).json()] == [slug]

        assert http.get(f"/api/meetings/{slug}/summary", headers=stranger).status_code == 404
        assert http.get(f"/api/meetings/{slug}/summary").status_code == 401
