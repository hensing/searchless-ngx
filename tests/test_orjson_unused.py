"""Guard: the embedded Chroma path must never call orjson.

orjson has open advisories with no fixed release (GHSA-x24x-6cph-g679,
GHSA-gxwc-9pfr-x84p, GHSA-8w9h-qcf8-jg86, GHSA-xx49-6mph-j9xm). It is installed
only as a chromadb dependency and imported by chromadb's HTTP client/server code;
our embedded PersistentClient goes through the Rust bindings and never calls it.
The Dependabot alerts were dismissed as "vulnerable code not used" on that basis.
If this test fails, that dismissal no longer holds: re-check the alerts.
"""

from unittest.mock import patch

import orjson

from tests.fake_embeddings import HashingEmbeddingFunction


def test_vector_store_never_calls_orjson(tmp_path, monkeypatch):
    calls: list[str] = []
    for name in ("dumps", "loads"):
        original = getattr(orjson, name)

        def counting(*args, _name=name, _orig=original, **kwargs):
            calls.append(_name)
            return _orig(*args, **kwargs)

        monkeypatch.setattr(orjson, name, counting)

    with (
        patch("core.config.settings.chroma_path", str(tmp_path / "chroma")),
        patch("semantic.vector_store.providers.get_embedding_function", return_value=HashingEmbeddingFunction()),
    ):
        from semantic.vector_store import VectorStore

        store = VectorStore()
        store._ensure_initialized()
        meta = {"document_id": 1, "title": "Rechnung", "tags": "Finance", "created": "2026-01-01", "cf_total": 12.5}
        store.add_chunks(
            document_id=1,
            chunks=["Rechnung Betrag 12 EUR", "Zahlbar bis Ende Januar"],
            chunk_ids=["doc_1_chunk_0", "doc_1_chunk_1"],
            metadatas=[meta, meta],
        )
        store.search("Rechnung", n_results=2, where_filter={"document_id": 1})
        store.get_document_metadata(1)
        store.get_document_chunks(1)
        store.update_metadatas(["doc_1_chunk_0"], [{**meta, "title": "Rechnung 2"}])
        store.scan_chroma_state()
        store.delete_document(1)

    assert calls == [], f"embedded Chroma called orjson: {calls}"
