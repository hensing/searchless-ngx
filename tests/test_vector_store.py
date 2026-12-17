from unittest.mock import MagicMock

import pytest

from api.paperless_client import PaperlessAPIClient
from semantic.sync_job import SyncJob


@pytest.fixture
def sync_job(paperless_client: PaperlessAPIClient):
    return SyncJob(client=paperless_client)

def test_sync_job_chunk_text(sync_job: SyncJob):
    """Short documents stay one chunk; long ones split into overlapping chunks."""
    assert sync_job._chunk_text("Rechnung\nBetrag 12 EUR") == ["Rechnung\nBetrag 12 EUR"]
    long_text = "\n".join(f"Position {i}: Artikel {i} 1,00 EUR" for i in range(400))
    chunks = sync_job._chunk_text(long_text)
    assert len(chunks) > 3
    assert all(len(c) <= 1600 for c in chunks)
    assert "\n" in chunks[0]  # line structure preserved


def test_vector_store_add_chunks(mock_vector_store):
    """Test adding chunks to ChromaDB and verify metadata gets attached properly."""
    mock_vector_store._ensure_initialized()

    document_id = 99
    chunks = ["Chunk 1 text", "Chunk 2 text"]
    chunk_ids = ["doc_99_chunk_0", "doc_99_chunk_1"]
    metadatas = [
        {"document_id": document_id, "title": "Test Doc", "tags": "Finance/Invoice", "document_type": "Receipt", "correspondent": "Amazon", "created": "2023-01-01", "modified": "2023-01-02", "cf_invoice_total": 150.5},
        {"document_id": document_id, "title": "Test Doc", "tags": "Finance/Invoice", "document_type": "Receipt", "correspondent": "Amazon", "created": "2023-01-01", "modified": "2023-01-02", "cf_invoice_total": 150.5}
    ]

    # Add chunks
    mock_vector_store.add_chunks(
        document_id=document_id,
        chunks=chunks,
        chunk_ids=chunk_ids,
        metadatas=metadatas
    )

    # Query back to verify using our wrapper (using the metadata filter)
    results = mock_vector_store.search("Chunk 1 text", n_results=5, where_filter={"document_id": document_id})

    assert "documents" in results
    # Since we are using an ephemeral mock embedding function (which just does hash/length or exact match),
    # results should reflect what we added.
    returned_docs = results["documents"][0]
    assert len(returned_docs) == 2
    assert "Chunk 1 text" in returned_docs or "Chunk 2 text" in returned_docs

    returned_metas = results["metadatas"][0]
    assert returned_metas[0]["document_id"] == 99
    assert returned_metas[0]["tags"] == "Finance/Invoice"
    assert returned_metas[0]["correspondent"] == "Amazon"
    assert returned_metas[0]["cf_invoice_total"] == 150.5
    assert returned_metas[0]["modified"] == "2023-01-02"

@pytest.mark.asyncio
async def test_lifecycle_management_skip_unmodified(mock_vector_store, sync_job, monkeypatch):
    """Test that syncing skips re-embedding if the modified timestamp hasn't changed."""
    # Pre-populate ChromaDB with a specific modified date
    mock_vector_store.add_chunks(
        document_id=50,
        chunks=["Old content"],
        chunk_ids=["doc_50_0"],
        metadatas=[{"document_id": 50, "modified": "2023-10-10T10:00:00Z"}]
    )

    # Mock the API client to return the SAME modified date
    mock_doc = {
        "id": 50,
        "content": "New content but same modified date?!",
        "modified": "2023-10-10T10:00:00Z"
    }

    async def mock_get_doc(*args, **kwargs):
        return mock_doc

    async def mock_refresh(*args, **kwargs):
        pass

    async def mock_get_notes(*args, **kwargs):
        return []

    monkeypatch.setattr(sync_job.client, "get_document", mock_get_doc)
    monkeypatch.setattr("semantic.sync_job.metadata_cache.refresh_if_needed", mock_refresh)
    monkeypatch.setattr(sync_job.client, "get_document_notes", mock_get_notes)

    # Track calls manually
    add_chunks_called = False

    # We must patch the global vector_store used in sync_job
    import semantic.sync_job
    original_add_chunks = semantic.sync_job.vector_store.add_chunks

    def mock_add_chunks(*args, **kwargs):
        nonlocal add_chunks_called
        add_chunks_called = True
        return original_add_chunks(*args, **kwargs)

    monkeypatch.setattr(semantic.sync_job.vector_store, "add_chunks", mock_add_chunks)

    await sync_job.sync_document(50)

    assert not add_chunks_called

    # Now change the modified date and test it updates
    mock_doc["modified"] = "2023-10-11T10:00:00Z"

    await sync_job.sync_document(50)

    assert add_chunks_called


def test_vector_store_delete_document(mock_vector_store):
    """Test deleting vector chunks for an orphaned document."""
    mock_vector_store._ensure_initialized()

    # Insert some dummy data
    mock_vector_store.add_chunks(
        document_id=100,
        chunks=["Delete me"],
        chunk_ids=["doc_100_0"],
        metadatas=[{"document_id": 100}]
    )

    # Verify it exists
    results = mock_vector_store.search("Delete me", where_filter={"document_id": 100})
    assert len(results["documents"][0]) == 1

    # Delete it
    mock_vector_store.delete_document(100)

    # Verify it's gone
    results2 = mock_vector_store.search("Delete me", where_filter={"document_id": 100})
    assert len(results2["documents"][0]) == 0


def test_signature_mismatch_raises():
    """A collection built with a different provider/model must fail loudly."""
    from semantic.vector_store import VectorStore
    store = VectorStore()
    store.collection = MagicMock()
    store.collection.metadata = {
        "embedding_provider": "google",
        "embedding_model": "models/gemini-embedding-001",
    }
    with pytest.raises(RuntimeError, match="mismatch"):
        store._verify_embedding_signature({
            "embedding_provider": "mistral",
            "embedding_model": "mistral-embed",
            "embedding_dim": 1024,
        })


def test_signature_legacy_collection_does_not_raise():
    """A pre-signature (legacy) collection only warns, never raises."""
    from semantic.vector_store import VectorStore
    store = VectorStore()
    store.collection = MagicMock()
    store.collection.metadata = {"description": "old"}
    # Should not raise.
    store._verify_embedding_signature({
        "embedding_provider": "mistral",
        "embedding_model": "mistral-embed",
        "embedding_dim": 1024,
    })


def test_signature_mismatch_on_index_schema():
    """An index built with the old schema/distance must be rejected loudly."""
    from semantic.vector_store import VectorStore
    store = VectorStore()
    store.collection = MagicMock()
    store.collection.metadata = {"embedding_provider": "mistral", "embedding_model": "mistral-embed-2312",
                                 "embedding_dim": 1024, "prefix_scheme": "none"}
    with pytest.raises(RuntimeError, match="index_schema"):
        store._verify_embedding_signature({
            "embedding_provider": "mistral", "embedding_model": "mistral-embed-2312", "embedding_dim": 1024,
            "prefix_scheme": "none", "distance": "cosine", "index_schema": 2,
        })
