"""Deepgram speech, fetched compressed.

LiveKit's Deepgram plugin only streams raw audio, 48 KB for every second of
speech. Measured from India, that often arrived slower than it plays: 2.4s of
speech took 12-24s to download, so Photon stuttered and lost words. The same
voice as MP3 is 4 KB a second and arrives faster than it plays.

Compressed speech has one catch: Deepgram prepares the whole text before it
sends any of it (1.4s for a short sentence, 4.6s for a full answer). So an answer
is fetched in pieces, all at once, and the first piece is kept short.

A piece that fails falls back to the plugin, so a problem here costs speed and
never the answer.
"""
from __future__ import annotations

import asyncio
import os
import re
from collections.abc import AsyncIterator, Callable

import httpx
import structlog
from livekit import rtc
from livekit.agents.utils.codecs import AudioStreamDecoder

log = structlog.get_logger()

_URL = "https://api.deepgram.com/v1/speak"
_SAMPLE_RATE = 24000
# Characters. The first piece decides how soon the caller hears anything; the
# rest load while it plays, so they can be longer and sound more natural.
_FIRST_PIECE = 80
_LATER_PIECE = 160
# The same line took anywhere from 1.4s to over 4s. Past the first limit a second
# request races the slow one; past the second, the plugin takes over.
_SLOW_SECONDS = 2.5
_GIVE_UP_SECONDS = 8.0
# Shared by every call this process handles, so only the first one fetches them.
_READY: dict[tuple[str, str], list[rtc.AudioFrame]] = {}
_PAUSES = (re.compile(r"[.!?]\s"), re.compile(r"[,;:\u2014\u2013]\s"))
_MIN_CLAUSE = 25


def _cut_at(text: str, limit: int) -> int:
    """Where to end the next piece: a natural pause if there is one."""
    for reach in (limit, _LATER_PIECE):
        for pause in _PAUSES:
            ends = [m.end() for m in pause.finditer(text, 0, reach + 1) if m.end() >= _MIN_CLAUSE]
            if ends:
                return ends[-1] if reach == limit else ends[0]
    space = text.rfind(" ", 1, _LATER_PIECE + 1)
    return space if space > 0 else _LATER_PIECE


def split_text(text: str) -> list[str]:
    pieces: list[str] = []
    text = text.strip()
    while text:
        limit = _LATER_PIECE if pieces else _FIRST_PIECE
        cut = len(text) if len(text) <= limit else _cut_at(text, limit)
        pieces.append(text[:cut].strip())
        text = text[cut:].lstrip()
    return pieces


class DeepgramVoice:
    def __init__(self, model: str, client: httpx.AsyncClient | None = None):
        self._model = model
        self._client = client or httpx.AsyncClient(
            headers={"Authorization": f"Token {os.environ.get('DEEPGRAM_API_KEY', '')}"},
            timeout=httpx.Timeout(_GIVE_UP_SECONDS, connect=4.0),
            # Reconnecting costs up to a second, so keep it open between turns.
            limits=httpx.Limits(keepalive_expiry=300.0),
        )

    async def prepare(self, phrases: list[str]) -> None:
        """Fetch lines known in advance, so saying them needs no network."""
        for phrase in phrases:
            if (self._model, phrase) not in _READY:
                _READY[self._model, phrase] = [frame async for frame in self._fetch(phrase)]

    async def frames(
        self, text: str, fallback: Callable[[str], AsyncIterator[rtc.AudioFrame]]
    ) -> AsyncIterator[rtc.AudioFrame]:
        if (self._model, text) in _READY:
            for frame in _READY[self._model, text]:
                yield frame
            return
        pieces = split_text(text)
        loading = [asyncio.create_task(self._load(piece)) for piece in pieces]
        try:
            for piece, task in zip(pieces, loading):
                try:
                    ready = await task
                except Exception as exc:  # noqa: BLE001 - a slow voice beats losing the words
                    log.warning("deepgram_voice.piece_failed", error=type(exc).__name__)
                    async for frame in fallback(piece):
                        yield frame
                    continue
                for frame in ready:
                    yield frame
        finally:
            for task in loading:
                task.cancel()
            await asyncio.gather(*loading, return_exceptions=True)

    async def _load(self, text: str) -> list[rtc.AudioFrame]:
        async def collect() -> list[rtc.AudioFrame]:
            return [frame async for frame in self._fetch(text)]

        tries = [asyncio.create_task(collect())]
        try:
            async with asyncio.timeout(_GIVE_UP_SECONDS):
                done, _ = await asyncio.wait(tries, timeout=_SLOW_SECONDS)
                if done and tries[0].exception() is None:
                    return tries[0].result()
                tries.append(asyncio.create_task(collect()))
                failure: Exception | None = None
                for finished in asyncio.as_completed(tries):
                    try:
                        return await finished
                    except httpx.HTTPError as exc:
                        failure = exc
                raise failure or RuntimeError("no audio")
        finally:
            for task in tries:
                task.cancel()
            await asyncio.gather(*tries, return_exceptions=True)

    async def _fetch(self, text: str) -> AsyncIterator[rtc.AudioFrame]:
        decoder = AudioStreamDecoder(sample_rate=_SAMPLE_RATE, num_channels=1, format="audio/mpeg")

        async def download() -> None:
            try:
                async with self._client.stream(
                    "POST",
                    _URL,
                    params={"model": self._model, "encoding": "mp3", "bit_rate": 32000},
                    json={"text": text},
                ) as response:
                    response.raise_for_status()
                    async for data in response.aiter_bytes():
                        decoder.push(data)
            finally:
                decoder.end_input()

        task = asyncio.create_task(download())
        try:
            async for frame in decoder:
                yield frame
            await task  # surfaces a failed download instead of ending quietly
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await decoder.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()
