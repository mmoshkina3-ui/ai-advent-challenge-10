"""Поиск дня 28 для вопросов по корпусу. Вызывается только живым прогоном."""

from __future__ import annotations

from typing import Any

import bridge


def open_retriever(index_name: str = "fixed") -> Any:
    day28 = bridge.load_day28()
    search = day28["bridge"].load_search()
    index = search.load_index(index_name)
    embedder = search.load_embedder()
    return search.open_retriever(
        strategy=index_name,
        mode="full",
        index=index,
        embedder=embedder,
    )


def fetch_hits(retriever: Any, question: str) -> list[dict[str, Any]]:
    result = retriever.retrieve(question, rewritten_query=None, mode="full")
    rows: list[dict[str, Any]] = []
    for hit in list(getattr(result, "hits", []) or []):
        if isinstance(hit, dict):
            data = dict(hit)
        elif hasattr(hit, "as_dict"):
            data = hit.as_dict()
        else:
            data = {
                "chunk_id": getattr(hit, "chunk_id", ""),
                "source": getattr(hit, "source", ""),
                "section": getattr(hit, "section", ""),
                "text": getattr(hit, "text", ""),
            }
        if not data.get("text"):
            data["text"] = data.get("preview") or ""
        rows.append(data)
    return rows
