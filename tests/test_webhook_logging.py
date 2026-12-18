"""Webhook and sync logs at INFO must not carry document content (titles, payload values)."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from loguru import logger

from server import app as app_module

MARKER = "Geheimer-Arztbrief-XYZ"


def _doc():
    return {"id": 4711, "title": MARKER, "content": "Befund", "correspondent": 1,
            "document_type": 2, "tags": [3], "created": "2026-01-01",
            "added": "2026-01-01T10:00:00Z", "modified": "2026-01-02T00:00:00Z",
            "custom_fields": []}


def _cache():
    c = MagicMock()
    c.refresh_if_needed = AsyncMock()
    c.get_correspondent_name.return_value = "Praxis"
    c.get_document_type_name.return_value = "Brief"
    c.get_tag_path.return_value = "Gesundheit"
    c.get_custom_field_info.return_value = ("Betrag", "monetary")
    return c


@pytest.mark.asyncio
async def test_webhook_sync_logs_no_content_at_info(mock_vector_store):
    store = mock_vector_store
    store._ensure_initialized()
    store.delete_document(4711)  # the ephemeral Chroma client is shared across tests
    client = MagicMock()
    client.get_document = AsyncMock(return_value=_doc())
    client.get_document_notes = AsyncMock(return_value=[])
    client.close = AsyncMock()

    logged = []
    sink = logger.add(lambda m: logged.append(str(m)), level="INFO")
    try:
        with (
            patch.object(app_module, "PaperlessAPIClient", return_value=client),
            patch("semantic.sync_job.vector_store", store),
            patch("semantic.sync_job.metadata_cache", _cache()),
        ):
            await app_module.process_sync({"document_id": 4711, "title": MARKER, "event": MARKER})
            await app_module.process_sync({"doc_url": MARKER})
            await app_module.process_sync({"document_id": MARKER})
    finally:
        logger.remove(sink)

    text = "".join(logged)
    assert "Webhook: document 4711 queued (sync)" in text
    assert "is NEW" in text
    assert MARKER not in text
