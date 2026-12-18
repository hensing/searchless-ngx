"""Reciprocal Rank Fusion of keyword (Tantivy) and vector rankings.

Pure functions, no I/O: the tool in server/mcp_tools.py fetches both rankings and
renders the fused result.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Hit:
    doc_id: int
    score: float
    keyword_rank: int | None
    vector_rank: int | None
    recency_rank: int | None = None

    @property
    def reason(self) -> str:
        if self.keyword_rank and self.vector_rank:
            return "keyword + semantic"
        return "keyword" if self.keyword_rank else "semantic"

    @property
    def best_rank(self) -> int:
        return min(r for r in (self.keyword_rank, self.vector_rank) if r)


def _ranks(ids: list[int]) -> dict[int, int]:
    """1-based rank of each ID; a repeated ID keeps its first (best) rank."""
    ranks: dict[int, int] = {}
    for i, doc_id in enumerate(ids, start=1):
        ranks.setdefault(doc_id, i)
    return ranks


def rrf_fuse(
    keyword_ids: list[int],
    vector_ids: list[int],
    k: int = 60,
    w_keyword: float = 1.0,
    w_vector: float = 1.0,
    recency_ids: list[int] | None = None,
    w_recency: float = 0.0,
) -> list[Hit]:
    """Fuse rankings: score = Σ weight / (k + rank).

    Documents found by both sides add up their contributions. The optional recency
    ranking (candidates sorted newest first) only re-orders documents that keyword or
    vector search found; it never adds documents. Ties are broken by the best
    keyword/vector rank, then by document ID, so the order is deterministic.
    """
    kw, vec = _ranks(keyword_ids), _ranks(vector_ids)
    rec = _ranks(recency_ids or []) if w_recency else {}
    hits = []
    for doc_id in kw.keys() | vec.keys():
        kr, vr, rr = kw.get(doc_id), vec.get(doc_id), rec.get(doc_id)
        score = (
            (w_keyword / (k + kr) if kr else 0.0)
            + (w_vector / (k + vr) if vr else 0.0)
            + (w_recency / (k + rr) if rr else 0.0)
        )
        hits.append(Hit(doc_id, score, kr, vr, rr))
    hits.sort(key=lambda h: (-h.score, h.best_rank, h.doc_id))
    return hits


def newest_first(created: dict[int, str]) -> list[int]:
    """Document IDs sorted by created date (ISO string), newest first; undated last."""
    dated = sorted((d for d in created if created[d]), key=lambda d: (created[d][:10], d), reverse=True)
    return dated + sorted(d for d in created if not created[d])
