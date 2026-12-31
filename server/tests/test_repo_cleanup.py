"""Deleting a repo must also remove its code from search.

Qdrant runs in-process (`:memory:`) so the real filter and delete are
exercised; Neo4j and Postgres are faked, so nothing needs to be running.
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.embedding import embedder  # noqa: E402
from app.models import Repo, RepoSourceType  # noqa: E402
from app.routers import mock as mock_router  # noqa: E402
from app.routers import repos as repos_router  # noqa: E402
from app.services import repo_cleanup  # noqa: E402
from app.tasks import ingestion  # noqa: E402

WORKSPACE = SimpleNamespace(id="ws")
USER = SimpleNamespace(id="user")


def make_repo(repo_id: str) -> Repo:
    return Repo(id=repo_id, name=repo_id, source_type=RepoSourceType.GITHUB, workspace_id="ws")


@pytest.fixture
def qdrant(monkeypatch):
    """Two repos in one workspace, two chunks each."""
    client = QdrantClient(":memory:")
    embedder._ensure_collection(client)
    client.upsert(
        embedder.COLLECTION,
        points=[
            PointStruct(
                id=i,
                vector=[1.0] + [0.0] * (embedder.VECTOR_SIZE - 1),
                payload={"repo_id": repo_id, "workspace_id": "ws", "text": "code"},
            )
            for i, repo_id in enumerate(["gone", "gone", "kept", "kept"], start=1)
        ],
    )
    monkeypatch.setattr(embedder, "_qdrant", client)
    monkeypatch.setattr(
        embedder,
        "embed_texts",
        lambda texts, input_type="document": [[1.0] + [0.0] * (embedder.VECTOR_SIZE - 1)] * len(texts),
    )
    return client


@pytest.fixture
def graph(monkeypatch):
    calls = SimpleNamespace(deleted=[], closed=0, error=None)

    class FakeGraph:
        async def delete_repo_graph(self, repo_id):
            if calls.error:
                raise calls.error
            calls.deleted.append(repo_id)

        async def close(self):
            calls.closed += 1

    monkeypatch.setattr(repo_cleanup, "Neo4jClient", FakeGraph)
    return calls


class FakeSession:
    """The few AsyncSession methods the delete routes use."""

    def __init__(self, repo):
        self.repo = repo
        self.deleted = []
        self.commits = 0

    async def get(self, _model, repo_id):
        return self.repo if self.repo and self.repo.id == repo_id else None

    async def execute(self, _query):
        return SimpleNamespace(scalars=lambda: SimpleNamespace(first=lambda: self.repo))

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        self.commits += 1


def searchable_repos() -> set[str]:
    """What a workspace-wide code search can still return."""
    hits = embedder._sync_vector_search(None, "how do refunds work", 10, workspace_id="ws")
    return {h["repo_id"] for h in hits}


async def test_deleted_repo_is_no_longer_searchable_and_others_are_untouched(qdrant, graph):
    assert searchable_repos() == {"gone", "kept"}
    session = FakeSession(make_repo("gone"))

    await repos_router.delete_repo("gone", session, USER, WORKSPACE)

    assert searchable_repos() == {"kept"}
    assert graph.deleted == ["gone"] and graph.closed == 1
    assert session.deleted == [session.repo] and session.commits == 1


async def test_disabling_the_mock_repo_purges_it_too(qdrant, graph):
    session = FakeSession(make_repo("gone"))

    result = await mock_router.disable_mock("github", session, WORKSPACE)

    assert result["removed"] is True
    assert searchable_repos() == {"kept"}
    assert graph.deleted == ["gone"] and session.commits == 1


async def test_failed_purge_keeps_the_repo_so_the_delete_can_be_retried(qdrant, graph):
    session = FakeSession(make_repo("gone"))
    graph.error = ConnectionError("neo4j down")
    with pytest.raises(ConnectionError):
        await repos_router.delete_repo("gone", session, USER, WORKSPACE)
    assert session.deleted == [] and session.commits == 0
    assert graph.closed == 1

    graph.error = None
    await repos_router.delete_repo("gone", session, USER, WORKSPACE)
    assert session.deleted == [session.repo]


async def test_another_workspaces_repo_is_not_purged(qdrant, graph):
    session = FakeSession(make_repo("gone"))
    with pytest.raises(repos_router.HTTPException) as exc:
        await repos_router.delete_repo("gone", session, USER, SimpleNamespace(id="other"))
    assert exc.value.status_code == 404
    assert searchable_repos() == {"gone", "kept"}
    assert graph.deleted == []


@pytest.mark.parametrize("still_exists", [True, False])
def test_ingest_cleans_up_only_if_its_repo_was_deleted(qdrant, graph, monkeypatch, still_exists):
    class SyncSession:
        def __init__(self, _engine):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def get(self, _model, repo_id):
            return make_repo(repo_id) if still_exists else None

    monkeypatch.setattr(ingestion, "Session", SyncSession)

    ingestion._purge_if_deleted(None, "gone")

    assert searchable_repos() == ({"gone", "kept"} if still_exists else {"kept"})
