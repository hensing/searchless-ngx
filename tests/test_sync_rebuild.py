"""Sync behaviour of the v0.6 index: notes chunks, context header, content hash, truncation."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from semantic.sync_job import SyncJob


def _doc(content="Rechnung\nSumme 10 EUR", modified="2026-01-01T00:00:00Z", title="Testrechnung"):
    return {"id": 7, "title": title, "content": content, "correspondent": 1, "document_type": 2,
            "tags": [3], "created": "2026-01-01", "added": "2026-01-01T10:00:00Z",
            "modified": modified, "custom_fields": []}


def _cache():
    c = MagicMock()
    c.refresh_if_needed = AsyncMock()
    c.get_correspondent_name.return_value = "Stadtwerke"
    c.get_document_type_name.return_value = "Rechnung"
    c.get_tag_path.return_value = "Haus/Energie"
    c.get_custom_field_info.return_value = ("Betrag", "monetary")
    return c


def _job(doc, notes=()):
    client = MagicMock()
    client.get_document = AsyncMock(return_value=doc)
    client.get_document_notes = AsyncMock(return_value=[{"note": n} for n in notes])
    return SyncJob(client)


@pytest.mark.asyncio
async def test_notes_become_own_chunk_and_header_is_embedded_only(mock_vector_store):
    store = mock_vector_store
    store._ensure_initialized()
    store.delete_document(7)
    spy = MagicMock(wraps=store.embedder.embed_documents)
    store.embedder.embed_documents = spy
    with patch("semantic.sync_job.vector_store", store), patch("semantic.sync_job.metadata_cache", _cache()):
        await _job(_doc(), notes=["Kaution prüfen"]).sync_document(7, force=True)

    got = store.get_document_chunks(7)
    kinds = sorted(m["kind"] for m in got["metadatas"])
    assert kinds == ["content", "notes"]
    stored = store.collection.get(where={"document_id": 7}, include=["documents"])["documents"]
    assert all(not d.startswith("Title:") for d in stored)          # stored body is clean
    embedded = spy.call_args.args[0]
    assert all(t.startswith("Title: Testrechnung") for t in embedded)  # header was embedded
    assert all(m["truncated"] is False and m["content_hash"] for m in got["metadatas"])


@pytest.mark.asyncio
async def test_unchanged_text_updates_metadata_without_reembedding(mock_vector_store):
    store = mock_vector_store
    store._ensure_initialized()
    store.delete_document(7)
    with patch("semantic.sync_job.vector_store", store), patch("semantic.sync_job.metadata_cache", _cache()):
        await _job(_doc()).sync_document(7)
        spy = MagicMock(wraps=store.embedder.embed_documents)
        store.embedder.embed_documents = spy
        # modified changes, text and header do not → metadata update only
        await _job(_doc(modified="2026-02-02T00:00:00Z")).sync_document(7)
        assert spy.call_count == 0
        assert store.get_document_metadata(7)["modified"] == "2026-02-02T00:00:00Z"
        # title changes → header changes → re-embed
        await _job(_doc(modified="2026-03-03T00:00:00Z", title="Neuer Titel")).sync_document(7)
        assert spy.call_count == 1


@pytest.mark.asyncio
async def test_truncation_is_flagged(mock_vector_store, monkeypatch):
    store = mock_vector_store
    store._ensure_initialized()
    store.delete_document(7)
    monkeypatch.setattr("semantic.sync_job.settings.max_chunks_per_doc", 3)
    long = "\n\n".join(f"Absatz {i} " + "Text " * 300 for i in range(20))
    with patch("semantic.sync_job.vector_store", store), patch("semantic.sync_job.metadata_cache", _cache()):
        await _job(_doc(content=long), notes=["Notiz"]).sync_document(7, force=True)
    metas = store.get_document_chunks(7)["metadatas"]
    assert len(metas) == 3
    assert all(m["truncated"] for m in metas)
    assert [m["kind"] for m in sorted(metas, key=lambda m: m["chunk_index"])] == ["content", "content", "notes"]
