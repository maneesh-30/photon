"""The server checks this key, so both sides must make the same one."""
from worker_key import worker_headers


def test_the_key_matches_the_servers(monkeypatch):
    # The same value is in server/tests/test_worker_key.py.
    monkeypatch.setenv("LIVEKIT_API_SECRET", "secret")
    assert worker_headers("abcd-efgh") == {
        "X-Worker-Key": "cff59e54abf8e5d07509891fd38e94a3de58184f894e295987967f5f964ddcab"
    }
