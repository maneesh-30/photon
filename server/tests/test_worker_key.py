"""Knowing a call's code must not be enough to write to its transcript."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import worker_key as module
from app.core.worker_key import require_worker, worker_key


def _settings(monkeypatch, secret="secret", env="development"):
    monkeypatch.setattr(
        module, "get_settings", lambda: SimpleNamespace(livekit_api_secret=secret, app_env=env)
    )


def test_the_key_matches_the_workers():
    # The same value is in call-agent/tests/test_worker_key.py.
    assert worker_key("secret", "abcd-efgh") == (
        "cff59e54abf8e5d07509891fd38e94a3de58184f894e295987967f5f964ddcab"
    )


def test_the_worker_gets_in(monkeypatch):
    _settings(monkeypatch)
    require_worker("abcd-efgh", worker_key("secret", "abcd-efgh"))


@pytest.mark.parametrize("key", [None, "", "é", "guess", worker_key("secret", "some-other")])
def test_anyone_else_is_refused(monkeypatch, key):
    _settings(monkeypatch)
    with pytest.raises(HTTPException) as refused:
        require_worker("abcd-efgh", key)
    assert refused.value.status_code == 401


def test_production_never_runs_unprotected(monkeypatch):
    _settings(monkeypatch, secret="", env="production")
    with pytest.raises(HTTPException):
        require_worker("abcd-efgh", None)
