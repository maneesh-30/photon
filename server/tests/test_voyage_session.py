"""The kept-open Voyage connection survives Voyage closing it while idle."""

import socket
import threading

import requests

from app.core.embedding.embedder import _voyage_session

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: keep-alive\r\n\r\nok"


def _server(answers):
    """Give one answer per connection. None means: read the request, then hang up."""
    listener = socket.create_server(("127.0.0.1", 0))
    seen = []

    def run():
        for answer in answers:
            conn, _ = listener.accept()
            data = b""
            while not data.endswith(b"{}"):  # the whole request, body included
                data += conn.recv(65536)
            seen.append(answer)
            if answer:
                conn.sendall(answer)
            conn.close()

    threading.Thread(target=run, daemon=True).start()
    return f"http://127.0.0.1:{listener.getsockname()[1]}/", seen


def _session():
    session = _voyage_session()
    session.mount("http://", session.get_adapter("https://voyage"))
    return session


def test_a_connection_closed_without_an_answer_is_tried_once_more():
    url, seen = _server([None, OK])
    assert _session().post(url, data="{}", timeout=5).text == "ok"
    assert len(seen) == 2


def test_a_plain_session_would_have_failed():
    url, _ = _server([None, OK])
    try:
        requests.Session().post(url, data="{}", timeout=5)
    except requests.exceptions.ConnectionError:
        return
    raise AssertionError("expected the old behaviour to fail")


def test_a_rate_limit_is_not_retried():
    limited = b"HTTP/1.1 429 Too Many Requests\r\nRetry-After: 9\r\nContent-Length: 0\r\n\r\n"
    url, seen = _server([limited, OK])
    assert _session().post(url, data="{}", timeout=5).status_code == 429
    assert len(seen) == 1
