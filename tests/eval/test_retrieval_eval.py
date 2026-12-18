"""Retrieval regression guard: sync the synthetic corpus, then measure recall@5 and MRR.

Runs the real sync path (SyncJob → chunking → embedding → Chroma) on an ephemeral
Chroma with the offline hashing embedder. Thresholds are set just below the values
measured when this was written; a drop means a pipeline regression (chunking,
metadata, note handling, query path), not a model-quality change.
"""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from server.hybrid import rrf_fuse
from tests.eval.corpus import DOCS, NOTES, QUERIES

K = 5
MIN_RECALL_AT_K = 0.9
MIN_MRR = 0.85  # baseline before the v0.6 rebuild: recall@5=1.00, MRR=0.96


def _paperless_doc(doc_id: int) -> dict:
    d = DOCS[doc_id]
    return {
        "id": doc_id,
        "title": d["title"],
        "content": d["content"],
        "correspondent": doc_id,          # one correspondent per doc, ids reused
        "document_type": doc_id,
        "tags": [doc_id * 10 + i for i in range(len(d["tags"]))],
        "created": d["created"],
        "added": d["created"] + "T10:00:00Z",
        "modified": d["created"] + "T10:00:00Z",
        "custom_fields": [],
    }


def _metadata_cache():
    cache = MagicMock()
    cache.refresh_if_needed = AsyncMock()
    cache.get_correspondent_name.side_effect = lambda i: DOCS[i]["correspondent"]
    cache.get_document_type_name.side_effect = lambda i: DOCS[i]["type"]
    cache.get_tag_path.side_effect = lambda t: DOCS[t // 10]["tags"][t % 10]
    cache.get_custom_field_info.return_value = ("Unknown Field", "string")
    cache.custom_fields = {}
    return cache


def _fake_keyword_ranking(query: str) -> list[int]:
    """Stand-in for the Tantivy side: OR over the query words, ranked by matched-word count."""
    words = {w.lower() for w in query.split() if len(w) >= 3}
    scored = []
    for doc_id, d in DOCS.items():
        text = " ".join([d["title"], d["content"], *NOTES.get(doc_id, [])]).lower()
        n = sum(w in text for w in words)
        if n:
            scored.append((-n, doc_id))
    return [doc_id for _, doc_id in sorted(scored)]


def _metrics(rankings: list[list[int]]) -> tuple[float, float, list[str]]:
    hits, rr, report = 0, 0.0, []
    for (query, expected), ranking in zip(QUERIES, rankings):
        ranking = ranking[:K]
        found = all(e in ranking for e in expected)
        hits += found
        rank = next((i + 1 for i, d in enumerate(ranking) if d in expected), None)
        rr += 1.0 / rank if rank else 0.0
        report.append(f"{'OK ' if found else 'MISS'} rank={rank} {query!r} → {ranking}")
    return hits / len(QUERIES), rr / len(QUERIES), report


def _doc_ranking(results: dict) -> list:
    ranking = []
    for meta in (results.get("metadatas") or [[]])[0]:
        doc_id = meta.get("document_id")
        if doc_id not in ranking:
            ranking.append(doc_id)
    return ranking


@pytest.mark.asyncio
async def test_retrieval_recall_and_mrr(mock_vector_store):
    store = mock_vector_store
    store._ensure_initialized()
    # The ephemeral client is shared across tests: start from an empty collection.
    store.client.delete_collection(store.collection_name)
    store.client = None
    store.collection = None
    store._ensure_initialized()

    from semantic.sync_job import SyncJob

    client = MagicMock()
    client.get_document = AsyncMock(side_effect=_paperless_doc)
    client.get_document_notes = AsyncMock(
        side_effect=lambda i: [{"note": n, "created": "2026-01-01"} for n in NOTES.get(i, [])]
    )

    with patch("semantic.sync_job.vector_store", store), \
         patch("semantic.sync_job.metadata_cache", _metadata_cache()):
        job = SyncJob(client)
        for doc_id in DOCS:
            await job.sync_document(doc_id, force=True)

    vector = [_doc_ranking(store.search(q, n_results=30)) for q, _ in QUERIES]
    recall, mrr, report = _metrics(vector)
    print("\n".join(report))
    print(f"vector: recall@{K}={recall:.2f} MRR={mrr:.2f}")
    assert recall >= MIN_RECALL_AT_K, "\n".join(report)
    assert mrr >= MIN_MRR, "\n".join(report)

    # Hybrid (search_documents): RRF of the fake keyword side and the vector side
    # must not be worse than vector-only.
    hybrid = [
        [h.doc_id for h in rrf_fuse(_fake_keyword_ranking(q), v)]
        for (q, _), v in zip(QUERIES, vector)
    ]
    h_recall, h_mrr, h_report = _metrics(hybrid)
    print("\n".join(h_report))
    print(f"hybrid: recall@{K}={h_recall:.2f} MRR={h_mrr:.2f}")
    assert h_recall >= recall, "\n".join(h_report)
    assert h_mrr >= mrr - 1e-9, "\n".join(h_report)
