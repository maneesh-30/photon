"""When the embedding provider refuses, Photon must still find real evidence,
and must never call a failed search "nothing found"."""
import pytest
from qdrant_client import QdrantClient

from app.agent.loop import _no_evidence_abstention
from app.core.embedding import embedder, keyword
from app.core.embedding.chunker import Chunk


def _chunk(n, repo, text, path):
    return Chunk(chunk_id=f"{repo}-{n}", repo_id=repo, file_path=path, language="javascript",
                 start_line=1, end_line=3, symbol_name=None, text=text, metadata={"workspace_id": "ws-" + repo})


@pytest.fixture
def voyage(monkeypatch):
    """An in-memory index, and a provider that can be told to refuse."""
    state = {"refuse": False, "calls": 0}

    def embed(texts, input_type="document"):
        state["calls"] += 1
        if state["refuse"]:
            raise RuntimeError("reduced rate limits of 3 RPM")
        return [[0.0, 1.0] + [0.0] * (embedder.VECTOR_SIZE - 2) for _ in texts]

    client = QdrantClient(":memory:")
    embedder._ensure_collection(client)
    monkeypatch.setattr(embedder, "_qdrant", client)
    monkeypatch.setattr(embedder, "embed_texts", embed)
    embedder._query_vectors.clear()
    yield state
    embedder._query_vectors.clear()


def _index():
    embedder.upsert_chunks([
        _chunk(1, "a", "const MAX_ATTEMPTS = 5; // webhook retries", "src/webhooks/deliver.js"),
        _chunk(2, "a", "export function refundPayment(id) {}", "src/payments/refund.js"),
    ])
    embedder.upsert_chunks([_chunk(1, "b", "webhook retry attempts for somebody else", "secret.js")])


def _search(question, repo="a"):
    return [h["file_path"] for h in embedder._sync_vector_search(repo, question, 5)]


def test_a_refused_question_is_answered_by_keywords(voyage):
    _index()
    voyage["refuse"] = True
    assert _search("How many times do you retry a webhook?") == ["src/webhooks/deliver.js"]


def test_keywords_stay_inside_the_repo(voyage):
    _index()
    voyage["refuse"] = True
    assert "secret.js" not in _search("webhook retry attempts")


def test_what_was_indexed_while_refused_is_still_found(voyage):
    voyage["refuse"] = True
    _index()
    voyage["refuse"] = False
    assert _search("how do refunds work") == ["src/payments/refund.js"]


def test_a_repeated_question_costs_nothing(voyage):
    _index()
    before = voyage["calls"]
    _search("same words")
    _search("same words")
    assert voyage["calls"] == before + 1


def test_unrelated_questions_still_find_nothing():
    docs = ["const MAX_ATTEMPTS = 5 // webhook retries", "function refundPayment(id) {}"]
    assert keyword.rank("What is your office Wi-Fi password?", docs, 5) == []


def test_a_failed_search_is_not_called_nothing_found():
    failed = {"tool": "search_code", "evidence": [], "note": "search_code failed: connection refused"}
    empty = {"tool": "search_docs", "evidence": []}
    assert "couldn't search" in _no_evidence_abstention([failed])
    assert "don't have evidence" in _no_evidence_abstention([failed, empty])
