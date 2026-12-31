"""Two identical code searches at the same moment cost one search."""

import asyncio

import pytest

from app.tools import code


@pytest.fixture
def searches(monkeypatch):
    seen = []

    async def fake(query, repo_id, workspace_id, top_k):
        seen.append((query, repo_id, top_k))
        await asyncio.sleep(0.02)
        if query == "broken":
            raise RuntimeError("rate limit")
        return [
            {"file_path": f"f{i}.js", "start_line": 1, "end_line": 2, "text": "x", "_score": 1 - i / 10, "repo_id": repo_id}
            for i in range(top_k)
        ]

    monkeypatch.setattr(code, "_retrieve_ranked", fake)
    return seen


async def test_the_same_search_at_the_same_time_is_shared(searches):
    big, small = await asyncio.gather(
        code.search_code("why five", "r1", top_k=8), code.search_code("why five", "r1", top_k=3)
    )
    assert len(searches) == 1
    assert (len(big["evidence"]), len(small["evidence"])) == (8, 3)


async def test_different_repos_never_share(searches):
    await asyncio.gather(code.search_code("why five", "r1"), code.search_code("why five", "r2"))
    assert len(searches) == 2


async def test_a_later_search_runs_again(searches):
    await code.search_code("why five", "r1")
    await code.search_code("why five", "r1")
    assert len(searches) == 2


async def test_a_failure_reaches_both_and_is_not_remembered(searches):
    first, second = await asyncio.gather(code.search_code("broken", "r1"), code.search_code("broken", "r1", top_k=3))
    assert first["status"] == second["status"] == "error"
    await code.search_code("broken", "r1")
    assert len(searches) == 2
