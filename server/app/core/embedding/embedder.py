from __future__ import annotations
import asyncio
import uuid
from collections import OrderedDict
from typing import NamedTuple

import requests
import structlog
import voyageai
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
)

from app.config import get_settings
from app.core.embedding import keyword
from app.core.embedding.chunker import Chunk

log = structlog.get_logger()
settings = get_settings()

COLLECTION = "code_chunks"
VECTOR_SIZE = 1024  # voyage-code-3 default output dimension
_KEYWORD_ONLY = "keyword_only"  # marks text stored while the provider was refusing

_qdrant: QdrantClient | None = None
_voyage: voyageai.Client | None = None


def get_qdrant() -> QdrantClient:
    global _qdrant
    if _qdrant is None:
        _qdrant = QdrantClient(host=settings.qdrant_host, port=settings.qdrant_port)
        _ensure_collection(_qdrant)
    return _qdrant


def _voyage_session() -> requests.Session:
    """One kept-open connection, with one quick second try.

    Voyage closes a connection that sits idle, and the next request on it fails
    with "Remote end closed connection". Both calls only read, so sending one
    again is safe. A rate limit (429) is not retried here.
    """
    session = requests.Session()
    retry = Retry(
        total=2, connect=2, read=1, status=0,
        allowed_methods=None, respect_retry_after_header=False,
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


def get_voyage() -> voyageai.Client:
    global _voyage
    if _voyage is None:
        # The library opens a connection per thread, so a search often paid for
        # a new one (~0.3s) on both its calls. One shared session keeps it open.
        voyageai.requestssession = _voyage_session()
        _voyage = voyageai.Client(api_key=settings.voyage_api_key)
    return _voyage


def create_if_missing(client: QdrantClient, name: str) -> None:
    """On a new install two requests can both find it missing, and Qdrant refuses
    the second one. That one has what it wanted, so it carries on."""
    if client.collection_exists(name):
        return
    try:
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE),
        )
    except UnexpectedResponse:
        if not client.collection_exists(name):
            raise


def _ensure_collection(client: QdrantClient) -> None:
    create_if_missing(client, COLLECTION)
    # Every search filters on one of these. Asking again for an index that
    # exists does nothing.
    for field, kind in (("repo_id", "keyword"), ("workspace_id", "keyword"), (_KEYWORD_ONLY, "bool")):
        client.create_payload_index(COLLECTION, field_name=field, field_schema=kind)


def embed_texts(texts: list[str], input_type: str = "document") -> list[list[float]]:
    """Call Voyage AI embedding API and return vectors."""
    client = get_voyage()
    result = client.embed(
        texts,
        model=settings.voyage_embedding_model,
        input_type=input_type,
    )
    return result.embeddings


def embed_for_index(texts: list[str]) -> tuple[list[list[float]], dict]:
    """Vectors for storing, plus what to add to each payload.

    If the provider refuses, the text is stored anyway and marked, so that
    search_points still finds it by its words. Losing it instead meant a repo
    could be reported READY with most of its files missing.
    """
    try:
        return embed_texts(texts, input_type="document"), {}
    except Exception as exc:  # noqa: BLE001 - any refusal means the same thing here
        log.warning("embedder.stored_without_vectors", count=len(texts), error=str(exc)[:200])
        return [[1.0] + [0.0] * (VECTOR_SIZE - 1) for _ in texts], {_KEYWORD_ONLY: True}


_query_vectors: OrderedDict[str, list[float]] = OrderedDict()  # recent questions, so a repeat costs nothing


def _query_vector(question: str) -> list[float]:
    if question in _query_vectors:
        _query_vectors.move_to_end(question)
        return _query_vectors[question]
    vector = embed_texts([question], input_type="query")[0]
    _query_vectors[question] = vector
    if len(_query_vectors) > 500:
        _query_vectors.popitem(last=False)
    return vector


class Found(NamedTuple):
    payload: dict
    score: float


def _keyword_points(collection: str, question: str, must: list, must_not: list, limit: int) -> list[Found]:
    payloads: list[dict] = []
    offset = None
    while len(payloads) < 20_000:
        points, offset = get_qdrant().scroll(
            collection_name=collection, scroll_filter=Filter(must=must, must_not=must_not),
            limit=1000, offset=offset, with_payload=True, with_vectors=False,
        )
        payloads.extend(p.payload for p in points if p.payload)
        if offset is None:
            break
    documents = [
        " ".join(str(p.get(k) or "") for k in ("file_path", "path", "symbol_name", "title", "summary", "text"))
        for p in payloads
    ]
    return [Found(payloads[i], score) for i, score in keyword.rank(question, documents, limit)]


def search_points(collection: str, question: str, query_filter: Filter | None, limit: int) -> list[Found]:
    """Search one collection by meaning, or by words if the provider refuses."""
    must = list(query_filter.must or []) if query_filter else []
    must_not = list(query_filter.must_not or []) if query_filter else []
    try:
        vector = _query_vector(question)
    except Exception as exc:  # noqa: BLE001 - a worse search beats a false "nothing found"
        log.warning("embedder.keyword_fallback", collection=collection, error=str(exc)[:200])
        return _keyword_points(collection, question, must, must_not, limit)

    marked = FieldCondition(key=_KEYWORD_ONLY, match=MatchValue(value=True))
    hits = get_qdrant().search(
        collection_name=collection, query_vector=vector, limit=limit, with_payload=True,
        query_filter=Filter(must=must, must_not=[*must_not, marked]),
    )
    found = [Found(dict(h.payload), float(h.score)) for h in hits if h.payload]
    # Whatever was stored while the provider was refusing.
    found += _keyword_points(collection, question, [*must, marked], must_not, limit)
    return sorted(found, key=lambda f: -f.score)[:limit]


def upsert_chunks(chunks: list[Chunk]) -> None:
    """Embed a batch of chunks and upsert into Qdrant."""
    if not chunks:
        return

    qdrant = get_qdrant()
    texts = [c.text for c in chunks]
    vectors, mark = embed_for_index(texts)

    points = [
        PointStruct(
            id=str(uuid.uuid5(uuid.NAMESPACE_URL, c.chunk_id)),
            vector=vec,
            payload={
                "chunk_id": c.chunk_id,
                "repo_id": c.repo_id,
                "file_path": c.file_path,
                "language": c.language,
                "start_line": c.start_line,
                "end_line": c.end_line,
                "symbol_name": c.symbol_name,
                "text": c.text,
                **c.metadata,
                **mark,
            },
        )
        for c, vec in zip(chunks, vectors)
    ]
    qdrant.upsert(collection_name=COLLECTION, points=points)
    log.info("embedder.upserted", count=len(points))


def _sync_vector_search(
    repo_id: str | None, question: str, top_k: int, workspace_id: str | None = None
) -> list[dict]:
    """Synchronous inner search — runs in a thread executor.

    repo_id=None + workspace_id set searches every repo in that workspace
    (chunks are tagged with workspace_id at ingest time — see
    app.tasks.ingestion) and lets relevance ranking sort out which repo's
    chunks actually answer the question. This is the multi-repo case: a
    workspace with several repos and no explicit repo named in the
    question. repo_id still wins when given — same single-repo behavior
    as before.
    """
    if repo_id:
        query_filter = Filter(must=[FieldCondition(key="repo_id", match=MatchValue(value=repo_id))])
    elif workspace_id:
        query_filter = Filter(must=[FieldCondition(key="workspace_id", match=MatchValue(value=workspace_id))])
    else:
        # Searching everyone's code is never what a caller means.
        raise ValueError("vector_search needs a repo_id or a workspace_id")

    hits = search_points(COLLECTION, question, query_filter, top_k)
    # Keep Qdrant's real cosine score on the payload. It used to be dropped
    # here, which forced every consumer to fake a score from rank order
    # (app.tools.code._rank_score) — so a 0.77 match and a 0.42 one looked
    # identical downstream, and a reranker had nothing to fuse with.
    results = []
    for hit in hits:
        if not hit.payload:
            continue
        payload = dict(hit.payload)
        payload["_score"] = float(hit.score)
        results.append(payload)
    log.info("embedder.search", repo_id=repo_id, workspace_id=workspace_id, hits=len(results))
    return results


async def vector_search(
    repo_id: str | None,
    question: str,
    top_k: int = 10,
    workspace_id: str | None = None,
) -> list[dict]:
    """Embed the query and search Qdrant. Runs blocking I/O in a thread."""
    return await asyncio.get_event_loop().run_in_executor(
        None, _sync_vector_search, repo_id, question, top_k, workspace_id
    )


def delete_repo_chunks(repo_id: str) -> None:
    """Remove all chunks for a repo from Qdrant."""
    qdrant = get_qdrant()
    qdrant.delete(
        collection_name=COLLECTION,
        points_selector=Filter(
            must=[FieldCondition(key="repo_id", match=MatchValue(value=repo_id))]
        ),
    )


