"""Keyword search, for when the embedding provider refuses or is unreachable.

Voyage's free plan allows three requests a minute. Without this, the fourth
question in a minute was answered "I found nothing", which is untrue: nothing
had been searched. This needs no outside service, so it always works. It is
plainly worse than the vector search and only ever stands in for it.
"""
from __future__ import annotations

import math
import re
from collections import Counter

_WORD = re.compile(r"[^\W_]+")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_COMMON = frozenset(
    "a an and any are as at be been but by can did do does for from get had has have how i if in into is it its "
    "many me much my no not of on or our please so tell than that the their them then there these they this to us "
    "still ever need want know work was we were what when where which who why will with would you your happen".split()
)
# A result must contain at least this share of what was asked, weighted so
# that rare words count for more. Below it, "nothing found" is the honest answer.
_MIN_COVERAGE = 0.22


def _stem(word: str) -> str:
    for ending, left in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)] + left
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def words(text: str) -> list[str]:
    """maxRetryAttempts, max_retry_attempts and "retries" all share a word."""
    found = _WORD.findall(_CAMEL.sub(" ", text))
    return [_stem(w) for w in (f.lower() for f in found) if w not in _COMMON]


def rank(question: str, documents: list[str], limit: int) -> list[tuple[int, float]]:
    """BM25. Returns (position in `documents`, score from 0 to 1), best first."""
    asked = set(words(question))
    if not asked or not documents:
        return []
    counts = [Counter(words(d)) for d in documents]
    average = sum(sum(c.values()) for c in counts) / len(counts) or 1
    rarity = {}
    for word in asked:
        holding = sum(1 for c in counts if word in c)
        rarity[word] = math.log(1 + (len(counts) - holding + 0.5) / (holding + 0.5))
    everything = sum(rarity.values())

    scored = []
    for position, c in enumerate(counts):
        coverage = sum(rarity[w] for w in asked if w in c) / everything
        if coverage < _MIN_COVERAGE:
            continue
        length = 0.25 + 0.75 * sum(c.values()) / average
        bm25 = sum(rarity[w] * c[w] * 2.5 / (c[w] + 1.5 * length) for w in asked if w in c)
        scored.append((bm25, position, coverage))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [(position, round(coverage, 4)) for _, position, coverage in scored[:limit]]
