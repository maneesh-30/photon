"""The first requests on a new install arrive together and must all succeed."""
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.config import get_settings
from app.core.embedding.embedder import create_if_missing


def test_a_collection_can_be_created_by_many_requests_at_once():
    from qdrant_client import QdrantClient

    client = QdrantClient(host=get_settings().qdrant_host, port=get_settings().qdrant_port, timeout=30)
    try:
        client.get_collections()
    except Exception:
        pytest.skip("Qdrant is not running")

    name = f"test_{uuid.uuid4().hex}"
    try:
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda _: create_if_missing(client, name), range(8)))
        assert client.collection_exists(name)
    finally:
        client.delete_collection(name)
