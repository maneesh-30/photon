"""Chunker guards — both regressions here were found by ingesting a real
TypeScript repo (rishik92/adventa-backend) and measuring answer accuracy
against ground truth read from its source.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.core.embedding.chunker import _contiguous_runs, chunk_file


@dataclass
class _Sym:
    name: str
    kind: str
    start_line: int
    end_line: int
    docstring: str = ""


@dataclass
class _Parsed:
    raw_text: str
    language: str = "typescript"
    symbols: list = field(default_factory=list)


def test_contiguous_runs_splits_on_gaps():
    assert _contiguous_runs([1, 2, 3, 10, 11, 50]) == [(1, 3), (10, 11), (50, 50)]
    assert _contiguous_runs([]) == []


def test_every_chunk_line_range_matches_its_own_text():
    """The locator must describe the text it actually holds.

    A symbol in the middle of a file splits the non-symbol lines into two
    runs — the imports above it and the wiring below. Gathering both into
    one chunk produced locators like "groupController.ts:L1-L1542" carrying
    3439 characters: a range 1500 lines wide whose snippet covers a tiny
    fraction of it. Citing that to a user is a fabricated locator, which
    the standing rule forbids outright.
    """
    lines = [f"line {i}\n" for i in range(1, 201)]
    parsed = _Parsed(
        raw_text="".join(lines),
        symbols=[_Sym(name="middle", kind="function", start_line=50, end_line=150)],
    )
    chunks = chunk_file("repo1", "src/big.ts", parsed, "/tmp")
    assert chunks
    for c in chunks:
        claimed = c.end_line - c.start_line + 1
        actual = len(c.text.splitlines())
        assert actual == claimed, (
            f"{c.file_path}:L{c.start_line}-L{c.end_line} claims {claimed} lines "
            f"but holds {actual}"
        )
        # And the text must really be the lines it names.
        assert c.text == "".join(lines[c.start_line - 1 : c.end_line])


def test_no_chunk_spans_the_hole_a_symbol_left():
    lines = [f"line {i}\n" for i in range(1, 201)]
    parsed = _Parsed(
        raw_text="".join(lines),
        symbols=[_Sym(name="middle", kind="function", start_line=50, end_line=150)],
    )
    chunks = chunk_file("repo1", "src/big.ts", parsed, "/tmp")
    non_symbol = [c for c in chunks if not c.symbol_name]
    assert non_symbol, "expected chunks for the lines outside the symbol"
    # None may straddle the symbol: a chunk starting before 50 must end
    # before 50, never continue past 150.
    for c in non_symbol:
        assert not (c.start_line < 50 and c.end_line > 150)


def test_chunks_respect_the_token_budget():
    """The old whitespace-word estimate undercounted code tokens ~2x, which
    is how 144-line chunks got past a 512-token ceiling."""
    from app.config import get_settings

    budget = get_settings().chunk_max_tokens
    dense = "".join(
        f'const value{i} = compute({{ a: {i}, b: "x" }}).then((r) => r.y);\n'
        for i in range(1, 401)
    )
    chunks = chunk_file("repo1", "src/dense.ts", _Parsed(raw_text=dense), "/tmp")
    assert chunks
    for c in chunks:
        # Allow one line of overshoot: a window is closed after the line
        # that crosses the budget.
        assert len(c.text) / 3.5 <= budget * 1.3, (
            f"chunk {c.start_line}-{c.end_line} is {len(c.text)} chars, "
            f"well past a {budget}-token budget"
        )
