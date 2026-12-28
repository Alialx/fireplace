"""Merges rankings from separate namespaces."""

from collections.abc import Sequence

from fireplace.memory.base import MemoryHit


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[MemoryHit]], *, limit: int = 10, k: int = 60
) -> list[MemoryHit]:
    """Combine rankings by position, since raw scores are not comparable across searches."""
    scores: dict[str, float] = {}
    hits: dict[str, MemoryHit] = {}
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            key = hit.record.record_id
            scores[key] = scores.get(key, 0.0) + 1 / (k + rank)
            hits.setdefault(key, hit)
    ordered = sorted(scores, key=lambda key: (-scores[key], key))
    return [MemoryHit(hits[key].record, scores[key]) for key in ordered[:limit]]
