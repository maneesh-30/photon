"""Photon's voice: fetched compressed, ready in advance where possible, and
never at the cost of the answer. No network: Deepgram is a mock transport.
"""
import asyncio
import io
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import av
import httpx
import numpy as np
import pytest

from adapters.deepgram_voice import DeepgramVoice, split_text
from small_talk import Turn, classify
from adapters.livekit_adapter import _ENDPOINTING, _GREETING_QUIET_SECONDS, LiveKitAdapter


def mp3(seconds=1.0):
    out = io.BytesIO()
    with av.open(out, "w", format="mp3") as container:
        stream = container.add_stream("mp3", rate=24000, layout="mono")
        tone = (np.sin(np.arange(int(24000 * seconds)) / 10) * 9000).astype(np.int16)
        frame = av.AudioFrame.from_ndarray(tone[None, :], format="s16", layout="mono")
        frame.sample_rate = 24000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    return out.getvalue()


async def no_fallback(text):
    raise AssertionError(f"fell back for {text!r}")
    yield


def voice(status=200, requests=None):
    def handle(request):
        if requests is not None:
            requests.append(request)
        return httpx.Response(status, content=mp3() if status == 200 else b"no")
    return DeepgramVoice("m", httpx.AsyncClient(transport=httpx.MockTransport(handle)))


async def seconds(frames):
    return sum([f.duration async for f in frames])


def test_speech_is_requested_compressed_and_decoded():
    requests = []
    assert asyncio.run(seconds(voice(requests=requests).frames("Hello.", no_fallback))) == pytest.approx(1.0, abs=0.15)
    assert requests[0].url.params["encoding"] == "mp3"


def test_a_prepared_line_needs_no_network():
    async def go():
        requests = []
        v = voice(requests=requests)
        await v.prepare(["One moment."])
        for _ in range(2):
            assert await seconds(v.frames("One moment.", no_fallback)) > 0.8
        return len(requests)
    assert asyncio.run(go()) == 1


def test_an_answer_is_split_at_pauses_without_losing_words():
    answer = ("Hmm, you purge it with purge repo index, it deletes the chunks from the search store and "
              "the graph before the row comes out. Deleting only the row leaves the code searchable.")
    assert split_text(answer)[0] == "Hmm, you purge it with purge repo index,"
    for text in (answer, "x" * 700, "One short line.", " ".join(["word"] * 200)):
        pieces = split_text(text)
        assert max(map(len, pieces)) <= 161
        assert "".join(pieces).replace(" ", "") == text.replace(" ", "")


def test_pieces_load_together_and_play_in_order():
    order = []

    async def handle(request):
        text = __import__("json").loads(request.content)["text"]
        await asyncio.sleep(0.6 if text.startswith("First") else 0.3)
        order.append(text)
        return httpx.Response(200, content=mp3(0.5 if text.startswith("First") else 1.5))

    async def go():
        v = DeepgramVoice("m", httpx.AsyncClient(transport=httpx.MockTransport(handle)))
        start = asyncio.get_running_loop().time()
        first = " ".join(["First"] + ["word"] * 12) + "."
        total = await seconds(v.frames(first + " " + " ".join(["Second"] + ["word"] * 25) + ".", no_fallback))
        return total, asyncio.get_running_loop().time() - start

    total, took = asyncio.run(go())
    assert total == pytest.approx(2.0, abs=0.25)
    assert order[0].startswith("Second") and len(order) == 2, "the second piece should not wait for the first"


def adapter():
    return LiveKitAdapter(SimpleNamespace(), SimpleNamespace(), voice_stack="deepgram")


def test_the_plugin_voice_takes_over_when_the_fast_one_fails():
    class Slow:
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def __aiter__(self): yield SimpleNamespace(frame="spoken by the plugin")

    async def go():
        a = adapter()
        a._tts = SimpleNamespace(synthesize=lambda text: Slow())
        return [f async for f in voice(status=503).frames("The answer.", a._plugin_frames)]
    assert asyncio.run(go()) == ["spoken by the plugin"]


def commits(*steps):
    """Feed (kind, value) events with pauses; count early end-of-turns."""
    async def go():
        a, count, waits = adapter(), [], [_ENDPOINTING["max_delay"]]
        a._session = SimpleNamespace(
            user_state="listening",
            commit_user_turn=lambda **k: count.append(waits[-1]),
            update_options=lambda endpointing_opts: waits.append(endpointing_opts["max_delay"]),
        )
        for kind, value in steps:
            if kind == "heard":
                a._on_transcribed(SimpleNamespace(is_final=True, transcript=value))
            elif kind == "hearing":
                a._on_transcribed(SimpleNamespace(is_final=False, transcript=value))
            elif kind == "state":
                a._session.user_state = value
                a._on_user_state(SimpleNamespace(new_state=value))
            else:
                await asyncio.sleep(value)
        assert all(wait == _ENDPOINTING["min_delay"] for wait in count), "commit would still wait"
        a._turn_finished()
        assert waits[-1] == _ENDPOINTING["max_delay"], "the next question lost its patience"
        return len(count)
    return asyncio.run(go())


LONG = _GREETING_QUIET_SECONDS + 0.2


def test_a_greeting_is_answered_without_the_long_wait():
    assert commits(("heard", "Hello, Photon."), ("heard", "How are you?"), ("wait", LONG)) == 1


def test_carrying_on_after_hello_is_not_cut_off():
    assert commits(("heard", "Hello Photon."), ("wait", 0.2), ("state", "speaking"), ("wait", LONG),
                   ("heard", "Why does the import fail?"), ("state", "listening"), ("wait", LONG)) == 0


def test_an_unfinished_question_still_gets_its_time():
    assert commits(("heard", "Oh, why do you"), ("wait", LONG)) == 0


def test_words_still_being_transcribed_are_waited_for():
    assert commits(("heard", "Hello Photon."), ("hearing", "Why does the"), ("state", "listening"), ("wait", LONG)) == 0


def test_how_are_you_is_a_greeting_but_a_question_starting_that_way_is_not():
    assert classify("How are you?") is Turn.GREETING
    assert classify("How are you storing the tokens?") is Turn.ANSWER


def test_a_stalled_connection_is_retried_and_the_line_is_said_once(monkeypatch):
    monkeypatch.setattr("adapters.deepgram_voice._SLOW_SECONDS", 0.5)
    tries = []

    async def handle(request):
        tries.append(request)
        if len(tries) == 1:
            await asyncio.sleep(30)
        return httpx.Response(200, content=mp3())

    v = DeepgramVoice("m", httpx.AsyncClient(transport=httpx.MockTransport(handle)))
    assert asyncio.run(seconds(v.frames("Hello.", no_fallback))) == pytest.approx(1.0, abs=0.15)
    assert len(tries) == 2
