"""OpenRouter's free plan stops at 50 requests a day. After that Photon must use
the backup provider, or say plainly that it cannot answer; never crash."""
import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from app.agent import loop
from app.core.llm import openrouter
from app.tools.evidence import make_evidence


@pytest.fixture
def providers(monkeypatch):
    """Stands in for both providers and records who was asked."""
    state = SimpleNamespace(asked=[], backup={"a": 200, "b": 200})

    def handle(request):
        body = json.loads(request.content)
        name = body["model"] if "backup.test" in str(request.url) else "openrouter"
        state.asked.append(name)
        if name == "openrouter":
            return httpx.Response(429, headers={"x-ratelimit-reset": str(int((time.time() + 3600) * 1000))},
                                  json={"error": {"message": "Rate limit exceeded: free-models-per-day"}})
        return httpx.Response(state.backup[name], json={"choices": [{"message": {"content": f"from {name}"}}]})

    monkeypatch.setattr(openrouter, "_client", httpx.Client(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(openrouter, "_spent_until", 0.0)
    monkeypatch.setattr(openrouter.settings, "backup_llm_url", "https://backup.test/chat")
    monkeypatch.setattr(openrouter.settings, "backup_llm_models", "a, b")
    monkeypatch.setattr(openrouter.settings, "backup_llm_api_key", "test")
    return state


def test_the_backup_answers_and_openrouter_is_not_asked_again(providers):
    assert openrouter.sync_chat("hi") == "from a"
    assert openrouter.sync_chat("hi") == "from a"
    assert providers.asked == ["openrouter", "a", "a"]


def test_the_next_backup_model_is_tried(providers):
    providers.backup["a"] = 429
    assert openrouter.sync_chat("hi") == "from b"


def test_without_a_backup_it_is_a_clear_error(providers, monkeypatch):
    monkeypatch.setattr(openrouter.settings, "backup_llm_api_key", "")
    with pytest.raises(openrouter.ModelUnavailable):
        openrouter.sync_chat("hi")


@pytest.mark.parametrize("found", [True, False])
def test_a_question_never_crashes_when_every_model_is_down(monkeypatch, found):
    async def down(*args, **kwargs):
        raise openrouter.ModelUnavailable("down")

    evidence = make_evidence("code", "src/deliver.js:L3-L3", "const MAX_ATTEMPTS = 5;", 0.9)

    async def dispatch(tool, args):
        return {"tool": tool, "status": "ok" if found else "empty", "evidence": [evidence] if found else [], "note": None}

    monkeypatch.setattr(loop, "generate", down)
    monkeypatch.setattr(loop, "dispatch", dispatch)
    result = asyncio.run(loop.answer_question("How many retries?", repo_id="r", allowed_tools={"search_code", "search_jira"}))
    assert result["confidence"] == "low"
    assert result["abstained"] is not found
    if found:
        assert evidence["id"] in result["answer"]
