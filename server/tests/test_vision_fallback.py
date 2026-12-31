"""A busy vision model must not leave Photon blind: OpenRouter gets backups to try."""

import pytest

from app.core.llm import openrouter


class _Reply:
    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": "Error E4172"}}]}


@pytest.mark.parametrize(
    "setting, expected",
    [("", None), ("free/b, free/c,", ["main/a", "free/b", "free/c"])],
)
def test_backup_models_are_sent_only_when_set(monkeypatch, setting, expected):
    sent = {}
    monkeypatch.setattr(openrouter.settings, "openrouter_vision_model", "main/a")
    monkeypatch.setattr(openrouter.settings, "openrouter_vision_fallbacks", setting)
    monkeypatch.setattr(openrouter._client, "post", lambda url, headers, json: sent.update(json) or _Reply())
    assert openrouter.sync_chat_vision("what is this?", b"jpg") == "Error E4172"
    assert sent["model"] == "main/a"
    assert sent.get("models") == expected
