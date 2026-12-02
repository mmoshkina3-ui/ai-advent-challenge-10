"""Конвейер поиска: вектор, фильтр, BM25, RRF и переформулировка."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import paths  # noqa: F401  # ставит day21 в sys.path
from embeddings import cosine
from store import ChunkIndex, Hit

from fuse import reciprocal_rank_fusion
from hits import RankedHit, ranked_from_any, replace_hit
from lexical import BM25Index
from rerank import filter_by_threshold, filter_hybrid, rerank_fused, rerank_hits, take_top, take_top_full
from rewrite import merge_search_queries
from settings import (
    DEFAULT_INDEX,
    DEFAULT_MODE,
    LEXICAL_K,
    LEXICAL_KEEP_RATIO,
    RRF_K,
    SCORE_THRESHOLD,
    TOP_K_AFTER,
    TOP_K_BEFORE,
)

SEARCH_QUERY_MODES = ("rewrite", "full")


@dataclass(frozen=True)
class RetrieveConfig:
    mode: str = DEFAULT_MODE
    index_name: str = DEFAULT_INDEX
    k_before: int = TOP_K_BEFORE
    k_after: int = TOP_K_AFTER
    score_threshold: float = SCORE_THRESHOLD
    rrf_k: int = RRF_K
    lexical_k: int = LEXICAL_K
    lexical_keep_ratio: float = LEXICAL_KEEP_RATIO


@dataclass
class RetrieveResult:
    query: str
    search_query: str
    rewritten_query: str | None
    mode: str
    index_name: str
    k_before: int
    k_after: int
    score_threshold: float
    hits: list[RankedHit]
    vector_hits: list[RankedHit]
    lexical_hits: list[RankedHit]
    dropped: int


RewriteFn = Callable[[str], str]


class Retriever:
    """Ищет в уже собранном индексе дня 21. Индекс не пересобирает."""

    def __init__(
        self,
        index: ChunkIndex,
        embedder: Any,
        config: RetrieveConfig | None = None,
        bm25: BM25Index | None = None,
    ) -> None:
        self.index = index
        self.embedder = embedder
        self.config = config or RetrieveConfig()
        self.bm25 = bm25 or BM25Index.from_chunks(index.chunks)
        self._chunks = {chunk.chunk_id: chunk for chunk in index.chunks}
        self._vectors = {
            chunk.chunk_id: vector
            for chunk, vector in zip(index.chunks, index.vectors)
        }

    def retrieve(
        self,
        query: str,
        *,
        rewritten_query: str | None = None,
        mode: str | None = None,
    ) -> RetrieveResult:
        if not (query or "").strip():
            raise ValueError("query не может быть пустым")
        config = self.config
        chosen = mode or config.mode
        rewritten = (rewritten_query or "").strip() or None
        if chosen == "full":
            search_query = merge_search_queries(query, rewritten)
            hits, dropped, vector_hits, lexical_hits = self._retrieve_full(query, rewritten)
        else:
            search_query = query
            if chosen in SEARCH_QUERY_MODES and rewritten:
                search_query = rewritten
            vector_hits = self.vector_search(search_query, k=config.k_before)
            lexical_hits: list[RankedHit] = []
            if chosen == "hybrid":
                lexical_hits = self.lexical_search(search_query, k=config.lexical_k)
            hits, dropped = self._select(chosen, search_query, vector_hits, lexical_hits)
        return RetrieveResult(
            query=query,
            search_query=search_query,
            rewritten_query=rewritten_query,
            mode=chosen,
            index_name=config.index_name,
            k_before=config.k_before,
            k_after=config.k_after,
            score_threshold=config.score_threshold,
            hits=hits,
            vector_hits=vector_hits,
            lexical_hits=lexical_hits,
            dropped=dropped,
        )

    def vector_search(self, query: str, k: int) -> list[RankedHit]:
        raw = self.index.search_text(query, self.embedder, k=k)
        hits: list[RankedHit] = []
        for item in raw:
            ranked = _from_index_hit(item, vector_score=_score_of(item), origins=("vector",))
            hits.append(ranked)
        return hits

    def lexical_search(self, query: str, k: int) -> list[RankedHit]:
        query_vector = self.embedder.embed_query(query)
        hits: list[RankedHit] = []
        for item in self.bm25.search(query, k=k):
            chunk = self._chunks.get(item.doc_id)
            if chunk is None:
                continue
            stored = self._vectors.get(item.doc_id)
            vector_score = cosine(query_vector, stored) if stored is not None else None
            hits.append(_from_chunk(chunk, score=item.score, vector_score=vector_score, lexical_score=item.score, origins=("lexical",)))
        return hits

    def _select(
        self,
        mode: str,
        query: str,
        vector_hits: list[RankedHit],
        lexical_hits: list[RankedHit],
    ) -> tuple[list[RankedHit], int]:
        config = self.config
        if mode in {"vector", "rewrite"}:
            return take_top(vector_hits, config.k_after), 0
        if mode == "vector_filter":
            kept = filter_by_threshold(vector_hits, threshold=config.score_threshold)
            dropped = len(vector_hits) - len(kept)
            reranked = rerank_hits(kept, query)
            return take_top(reranked, config.k_after), dropped
        if mode == "hybrid":
            fused = reciprocal_rank_fusion([vector_hits, lexical_hits], k=config.rrf_k)
            return take_top(fused, config.k_after), 0
        raise ValueError(f"Неизвестный режим поиска: {mode}")

    def _retrieve_full(
        self,
        query: str,
        rewritten: str | None,
    ) -> tuple[list[RankedHit], int, list[RankedHit], list[RankedHit]]:
        config = self.config
        union = merge_search_queries(query, rewritten)
        lists: list[list[RankedHit]] = [
            self.vector_search(query, k=config.k_before),
            self.lexical_search(query, k=config.lexical_k),
        ]
        if rewritten and rewritten != query:
            lists.append(self.vector_search(rewritten, k=config.k_before))
            lists.append(self.lexical_search(rewritten, k=config.lexical_k))
        vector_hits = lists[0]
        lexical_hits = lists[1]
        fused = reciprocal_rank_fusion(lists, k=config.rrf_k)
        kept = filter_hybrid(
            fused,
            threshold=config.score_threshold,
            lexical_keep_ratio=config.lexical_keep_ratio,
            query=union,
        )
        dropped = len(fused) - len(kept)
        reranked = rerank_fused(kept, union)
        return take_top_full(reranked, config.k_after, query=union), dropped, vector_hits, lexical_hits


def _score_of(hit: Any) -> float:
    if isinstance(hit, dict):
        return float(hit.get("score") or 0.0)
    return float(getattr(hit, "score", 0.0) or 0.0)


def _from_index_hit(hit: Any, **overrides: Any) -> RankedHit:
    if isinstance(hit, RankedHit):
        return replace_hit(hit, **overrides) if overrides else hit
    return ranked_from_any(hit, **overrides)


def _from_chunk(chunk: Any, **overrides: Any) -> RankedHit:
    if isinstance(chunk, Hit):
        return ranked_from_any(chunk, **overrides)
    return ranked_from_any(
        {
            "chunk_id": getattr(chunk, "chunk_id", ""),
            "source": getattr(chunk, "source", ""),
            "title": getattr(chunk, "title", ""),
            "file": getattr(chunk, "file", ""),
            "section": getattr(chunk, "section", ""),
            "strategy": getattr(chunk, "strategy", ""),
            "start": getattr(chunk, "start", 0),
            "end": getattr(chunk, "end", 0),
            "char_length": getattr(chunk, "char_length", len(getattr(chunk, "text", "") or "")),
            "kind": getattr(chunk, "kind", ""),
            "text": getattr(chunk, "text", ""),
            "score": 0.0,
        },
        **overrides,
    )
