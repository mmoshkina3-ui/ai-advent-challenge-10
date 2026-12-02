"""Фильтр по порогу косинуса и эвристический реранк без отдельной модели."""

from __future__ import annotations

from lexical import identifier_tokens, tokenize
from hits import RankedHit, ensure_ranked, replace_hit
from settings import (
    IDENTIFIER_WEIGHT,
    LEXICAL_KEEP_RATIO,
    OVERLAP_WEIGHT,
    SCORE_THRESHOLD,
    TOP_K_AFTER,
)


def overlap_ratio(query: str, text: str) -> float:
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return 0.0
    document_tokens = set(tokenize(text))
    return len(query_tokens & document_tokens) / len(query_tokens)


def has_identifier_overlap(query: str, text: str) -> bool:
    identifiers = identifier_tokens(query)
    if not identifiers:
        return False
    document = set(tokenize(text))
    return any(token in document for token in identifiers)


def heuristic_score(
    hit: RankedHit,
    query: str,
    *,
    overlap_weight: float = OVERLAP_WEIGHT,
    identifier_weight: float = IDENTIFIER_WEIGHT,
) -> float:
    base = hit.vector_score if hit.vector_score is not None else hit.score
    bonus = overlap_weight * overlap_ratio(query, hit.text)
    if has_identifier_overlap(query, hit.text):
        bonus += identifier_weight
    return float(base) + bonus


def rerank_hits(
    hits: list[RankedHit],
    query: str,
    *,
    overlap_weight: float = OVERLAP_WEIGHT,
    identifier_weight: float = IDENTIFIER_WEIGHT,
) -> list[RankedHit]:
    ranked = []
    for hit in ensure_ranked(hits):
        ranked.append(
            replace_hit(
                hit,
                score=heuristic_score(
                    hit,
                    query,
                    overlap_weight=overlap_weight,
                    identifier_weight=identifier_weight,
                ),
            )
        )
    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked


def filter_by_threshold(
    hits: list[RankedHit],
    *,
    threshold: float = SCORE_THRESHOLD,
) -> list[RankedHit]:
    """Оставляет чанки с косинусом не ниже порога. Пустую выдачу не дополняет."""
    kept: list[RankedHit] = []
    for hit in ensure_ranked(hits):
        score = hit.vector_score
        if score is not None and score >= threshold:
            kept.append(hit)
    return kept


def filter_hybrid(
    hits: list[RankedHit],
    *,
    threshold: float = SCORE_THRESHOLD,
    lexical_keep_ratio: float = LEXICAL_KEEP_RATIO,
    query: str = "",
) -> list[RankedHit]:
    """Косинусный порог, плюс сильные лексические совпадения (даже при низком косинусе)."""
    ranked = ensure_ranked(hits)
    lexical_scores = [hit.lexical_score for hit in ranked if hit.lexical_score is not None]
    lexical_floor = max(lexical_scores) * lexical_keep_ratio if lexical_scores else None
    kept: list[RankedHit] = []
    for hit in ranked:
        cosine = hit.vector_score
        if cosine is not None and cosine >= threshold:
            kept.append(hit)
            continue
        strong_lexical = (
            hit.lexical_score is not None
            and lexical_floor is not None
            and hit.lexical_score >= lexical_floor
        )
        if strong_lexical or (query and has_identifier_overlap(query, hit.text)):
            kept.append(hit)
    return kept


def take_top(hits: list[RankedHit], k: int = TOP_K_AFTER) -> list[RankedHit]:
    if k < 1:
        raise ValueError("k должен быть >= 1")
    return list(hits[:k])
