"""Слияние ранжированных списков методом Reciprocal Rank Fusion."""

from __future__ import annotations

from settings import RRF_K
from hits import RankedHit, ensure_ranked, merge_hits, replace_hit


def rrf_score(rank: int, k: int = RRF_K) -> float:
    if rank < 1:
        raise ValueError("rank должен быть >= 1")
    if k < 1:
        raise ValueError("k должен быть >= 1")
    return 1.0 / (k + rank)


def reciprocal_rank_fusion(
    ranked_lists: list[list[RankedHit]],
    *,
    k: int = RRF_K,
) -> list[RankedHit]:
    """Объединяет несколько выдач. Ранг в каждом списке считается с единицы."""
    if k < 1:
        raise ValueError("k должен быть >= 1")
    combined: dict[str, RankedHit] = {}
    scores: dict[str, float] = {}
    for hits in ranked_lists:
        for rank, hit in enumerate(ensure_ranked(hits), start=1):
            addition = rrf_score(rank, k=k)
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + addition
            if hit.chunk_id in combined:
                combined[hit.chunk_id] = merge_hits(combined[hit.chunk_id], hit)
            else:
                combined[hit.chunk_id] = hit
    fused: list[RankedHit] = []
    for chunk_id, total in scores.items():
        hit = combined[chunk_id]
        fused.append(replace_hit(hit, rrf_score=total, score=total))
    fused.sort(key=lambda item: item.score, reverse=True)
    return fused
