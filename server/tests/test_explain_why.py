"""explain_why must cite a real repo's own commits, never the demo fixtures.

Uses throwaway git repos, so nothing needs to be running.
"""
from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest

from app.seed.loader import REPO_PATH, load_commits
from app.services.git_history import MAX_COMMITS, commits_touching
from app.tools import provenance

DEMO_HASHES = {c["hash"] for c in load_commits()}


def git(root, *args):
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    for who in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{who}_NAME": "Asha", f"GIT_{who}_EMAIL": "asha@example.test"}
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


def commit(root, path, text, message):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init")
    # app/pricing.py is also a path in the demo company's fixtures.
    commit(root, "app/pricing.py", "a = 1\n", "Add pricing")
    commit(root, "app/other.py", "b = 1\n", "Unrelated change")
    commit(root, "app/pricing.py", "a = 2\n", "Double the rate for ₹ invoices (#7)")
    return root


async def explain(monkeypatch, path, **row):
    monkeypatch.setattr(provenance, "_load_repo", lambda _id: SimpleNamespace(**row))
    return await provenance.explain_why(path, "some-repo")


async def test_a_real_repo_cites_its_own_commits(repo, monkeypatch):
    result = await explain(monkeypatch, "app/pricing.py", source_url="https://github.com/a/b", local_path=str(repo))
    cited = [e for e in result["evidence"] if e["source_type"] != "code"]
    assert [e["source_type"] for e in cited] == ["commit", "commit"]
    assert "₹ invoices (#7) (Asha" in cited[0]["snippet"] and "Add pricing" in cited[1]["snippet"]


async def test_a_repo_without_history_cites_nothing(tmp_path, monkeypatch):
    result = await explain(monkeypatch, "app/pricing.py", source_url="https://github.com/a/b", local_path=str(tmp_path))
    assert {e["source_type"] for e in result["evidence"]} == {"code"}
    assert "no commit history" in result["note"]


async def test_the_demo_repo_keeps_its_full_chain(monkeypatch):
    result = await explain(monkeypatch, "app/pricing.py", source_url=REPO_PATH, local_path="unused")
    assert {"commit", "pr", "slack"} <= {e["source_type"] for e in result["evidence"]}
    assert any(e["locator"].removeprefix("commit:") in DEMO_HASHES for e in result["evidence"])


def test_a_cut_off_history_does_not_blame_the_last_commit(repo, tmp_path):
    shallow = tmp_path / "shallow"
    git(tmp_path, "clone", "--depth=1", repo.as_uri(), str(shallow))
    assert commits_touching(str(shallow), "app/other.py") == (
        [], "no commits found for 'app/other.py' in the downloaded history"
    )


def test_a_folder_inside_another_repo_does_not_borrow_its_history(repo):
    assert commits_touching(str(repo / "app"), "pricing.py")[0] == []


def test_a_partial_path_must_match_exactly_one_file(repo):
    assert len(commits_touching(str(repo), "pricing.py")[0]) == 2
    commit(repo, "old/pricing.py", "c = 1\n", "Second pricing file")
    assert commits_touching(str(repo), "pricing.py")[0] == []


def test_a_long_history_keeps_the_newest_and_the_first(repo):
    for i in range(6):
        commit(repo, "app/pricing.py", f"a = {i + 10}\n", f"Change {i}")
    messages = [c["message"] for c in commits_touching(str(repo), "app/pricing.py")[0]]
    assert len(messages) == MAX_COMMITS
    assert messages[0] == "Change 5" and messages[-1] == "Add pricing"
