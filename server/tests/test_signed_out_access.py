"""Knowing an id is not proof of belonging: every route that takes a workspace
or repo id must check it, and guests in a call must still get through.

Needs the API running (`uvicorn app.main:app --port 8000`); skips if not.
"""
import time

import httpx
import pytest

API = "http://localhost:8000"


def _api_up() -> bool:
    try:
        return httpx.get(f"{API}/health", timeout=3).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _api_up(), reason="brain-api not running on :8000")


@pytest.fixture(scope="module")
def http():
    with httpx.Client(base_url=API, timeout=30) as c:
        yield c


@pytest.fixture(scope="module")
def people(http):
    """An owner with a workspace, and somebody else with their own."""
    stamp = int(time.time() * 1000)
    out = []
    for name in ("gate-owner", "gate-stranger"):
        user = {"email": f"{name}{stamp}@example.test", "password": "hunter2hunter2"}
        assert http.post("/api/auth/signup", json=user).status_code == 201
        login = http.post("/api/auth/login", data={"username": user["email"], "password": user["password"]}).json()
        out.append({"headers": {"Authorization": f"Bearer {login['access_token']}"}, "ws": login["workspace"]["id"]})
    return out


def _tool(http, headers, ws):
    return http.post("/api/tools/search_past_calls", headers=headers, json={"args": {"query": "refund", "workspace_id": ws}})


@pytest.mark.parametrize("path", ["/api/agent/ask", "/api/agent/ask/stream"])
def test_asking_about_a_workspace_needs_membership(http, people, path):
    owner, stranger = people
    body = {"question": "what is the api key?", "workspace_id": owner["ws"]}
    assert http.post(path, json=body).status_code == 401
    assert http.post(path, json=body, headers=stranger["headers"]).status_code == 404


def test_tools_need_membership(http, people):
    owner, stranger = people
    assert _tool(http, {}, owner["ws"]).status_code == 401
    assert _tool(http, stranger["headers"], owner["ws"]).status_code == 404
    assert _tool(http, owner["headers"], owner["ws"]).status_code == 200


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/files/x/tree"), ("GET", "/api/graph/x"), ("GET", "/api/jobs/x"),
    ("GET", "/api/annotations/repo/x"), ("GET", "/api/repos/x/learning-path"), ("POST", "/api/query"),
])
def test_repo_routes_need_a_sign_in(http, method, path):
    assert http.request(method, path, json={"repo_id": "x", "question": "hi"}).status_code == 401


def test_searching_with_no_repo_and_no_workspace_is_refused():
    from app.core.embedding.embedder import _sync_vector_search

    with pytest.raises(ValueError):
        _sync_vector_search(None, "how are payments retried", 5)
