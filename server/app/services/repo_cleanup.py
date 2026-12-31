"""Remove everything a repo's ingest wrote outside Postgres.

Deleting only the Repo row leaves its code in Qdrant, where a
workspace-wide search_code filters on workspace_id and never looks at the
repos table — so the agent keeps citing a repo the dashboard says is gone.
"""
from __future__ import annotations

import asyncio

import structlog

from app.core.embedding.embedder import delete_repo_chunks
from app.core.graph.builder import Neo4jClient

log = structlog.get_logger()


async def purge_repo_index(repo_id: str) -> None:
    """Delete a repo's code chunks (Qdrant) and structure graph (Neo4j).

    Call this BEFORE deleting the row, and let failures propagate: the repo
    then stays listed and the delete can be retried. The other order would
    lose the only handle on data that is still searchable. Both deletes are
    idempotent, so a retry after a partial failure is safe.
    """
    await asyncio.to_thread(delete_repo_chunks, repo_id)

    graph = Neo4jClient()
    try:
        await graph.delete_repo_graph(repo_id)
    finally:
        await graph.close()
    log.info("repo.index_purged", repo_id=repo_id)
