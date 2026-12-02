"""Фильтр по порогу косинуса и эвристический реранк без отдельной модели."""

from __future__ import annotations

from lexical import identifier_tokens, tokenize
from hits import RankedHit, ensure_ranked, replace_hit
from settings import (
    IDENTIFIER_LOOKAHEAD,
    IDENTIFIER_WEIGHT,
    LEXICAL_KEEP_RANK,
    LEXICAL_KEEP_RATIO,
    LEXICAL_QUOTA,
    OVERLAP_WEIGHT,
    SCORE_THRESHOLD,
    TOP_K_AFTER,
    TOP_K_FULL_CAP,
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


def rerank_fused(
    hits: list[RankedHit],
    query: str,
    *,
    overlap_weight: float = OVERLAP_WEIGHT,
    identifier_weight: float = IDENTIFIER_WEIGHT,
) -> list[RankedHit]:
    """Реранк полной выдачи: база — RRF, без замены порядка на чистый косинус."""
    ranked: list[RankedHit] = []
    for hit in ensure_ranked(hits):
        base = hit.rrf_score if hit.rrf_score is not None else hit.score
        factor = 1.0 + overlap_weight * overlap_ratio(query, hit.text)
        if has_identifier_overlap(query, hit.text):
            factor += identifier_weight
        ranked.append(replace_hit(hit, score=float(base) * factor))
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
    lexical_keep_rank: int = LEXICAL_KEEP_RANK,
    query: str = "",
) -> list[RankedHit]:
    """Косинусный порог, плюс сильные лексические и точные совпадения идентификаторов."""
    ranked = ensure_ranked(hits)
    lexical_hits = [hit for hit in ranked if hit.lexical_score is not None]
    lexical_scores = [hit.lexical_score or 0.0 for hit in lexical_hits]
    lexical_floor = max(lexical_scores) * lexical_keep_ratio if lexical_scores else None
    protected_ids = {
        hit.chunk_id
        for hit in sorted(lexical_hits, key=lambda item: item.lexical_score or 0.0, reverse=True)[
            : max(0, lexical_keep_rank)
        ]
    }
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
        if (
            strong_lexical
            or hit.chunk_id in protected_ids
            or (query and has_identifier_overlap(query, hit.text))
        ):
            kept.append(hit)
    return kept


def take_top(hits: list[RankedHit], k: int = TOP_K_AFTER) -> list[RankedHit]:
    if k < 1:
        raise ValueError("k должен быть >= 1")
    return list(hits[:k])


def _is_strong_identifier(token: str) -> bool:
    """Имя, маркер, версия или код — не голое число вроде номера дня."""
    return (
        "_" in token
        or "-" in token
        or ":" in token
        or (any(char.isalpha() for char in token) and any(char.isdigit() for char in token))
    )


def _identifiers(hit: RankedHit) -> set[str]:
    return set(identifier_tokens(hit.text))


def _strong_identifiers(hit: RankedHit) -> set[str]:
    return {token for token in _identifiers(hit) if _is_strong_identifier(token)}


def take_top_full(
    hits: list[RankedHit],
    k: int = TOP_K_AFTER,
    *,
    query: str = "",
    lexical_quota: int = LEXICAL_QUOTA,
    identifier_lookahead: int = IDENTIFIER_LOOKAHEAD,
    cap: int = TOP_K_FULL_CAP,
) -> list[RankedHit]:
    """Топ-K для полного пайплайна: квота лексики и добор чанков с новыми идентификаторами.

    Уже попавшие в топ чанки с уникальными идентификаторами не вытесняются:
    недостающие сильные попадания добавляются до cap, а не подменяют выдачу.
    """
    if k < 1:
        raise ValueError("k должен быть >= 1")
    if cap < k:
        cap = k
    ranked = list(hits)
    if not ranked:
        return []
    chosen = take_top(ranked, k)
    chosen_ids = {hit.chunk_id for hit in chosen}
    order = {hit.chunk_id: index for index, hit in enumerate(ranked)}
    lexical_best = [
        hit
        for hit in sorted(ranked, key=lambda item: item.lexical_score or -1.0, reverse=True)
        if hit.lexical_score is not None
    ]

    def already_covered() -> set[str]:
        tokens: set[str] = set()
        for hit in chosen:
            tokens |= _strong_identifiers(hit)
        return tokens

    def append(hit: RankedHit) -> bool:
        if hit.chunk_id in chosen_ids or len(chosen) >= cap:
            return False
        chosen.append(hit)
        chosen_ids.add(hit.chunk_id)
        return True

    for hit in lexical_best[: max(0, lexical_quota)]:
        append(hit)

    covered = already_covered()
    start = min(k, len(ranked))
    end = min(len(ranked), start + max(0, identifier_lookahead))
    # query оставлен в сигнатуре: сравнение с запросом не обязательно,
    # потому что нужное имя часто является ответом, а не частью вопроса.
    _ = query
    for hit in ranked[start:end]:
        extra = _strong_identifiers(hit) - covered
        if not extra:
            continue
        if append(hit):
            covered = already_covered()

    chosen.sort(key=lambda item: order[item.chunk_id])
    return chosen
