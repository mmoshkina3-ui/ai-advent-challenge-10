"""Оценка выдачи до/после восстановления, источников и сохранности цели."""

from __future__ import annotations

from typing import Any, Sequence

from memory import TaskMemory, normalize_goal
from support import load_day22_eval


def needed_chunk_found(hits: Sequence[Any], spec: dict[str, Any]) -> bool:
    return bool(load_day22_eval().needed_chunk_found(list(hits or []), spec))


def hit_as_dict(hit: Any) -> dict[str, Any]:
    if isinstance(hit, dict):
        data = dict(hit)
    elif hasattr(hit, "as_dict"):
        data = hit.as_dict()
    else:
        data = {
            "chunk_id": getattr(hit, "chunk_id", ""),
            "source": getattr(hit, "source", ""),
            "section": getattr(hit, "section", ""),
            "title": getattr(hit, "title", ""),
            "score": getattr(hit, "score", None),
            "text": getattr(hit, "text", "") or getattr(hit, "preview", ""),
        }
    if not data.get("preview"):
        data["preview"] = (data.get("text") or "")[:400]
    return data


def slim_hits(hits: Sequence[Any], *, with_text: bool = True) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for hit in hits or []:
        item = hit_as_dict(hit)
        packed = {
            "chunk_id": item.get("chunk_id") or "",
            "source": item.get("source") or item.get("file") or "",
            "section": item.get("section") or "",
            "score": item.get("score"),
            "preview": (item.get("preview") or item.get("text") or "")[:400],
        }
        if with_text:
            packed["text"] = item.get("text") or item.get("preview") or ""
        rows.append(packed)
    return rows


def sources_present(sources: Sequence[Any] | None, hits: Sequence[Any] | None = None) -> bool:
    if sources:
        for item in sources:
            if isinstance(item, dict):
                if item.get("source") or item.get("chunk_id") or item.get("section"):
                    return True
            elif getattr(item, "source", "") or getattr(item, "chunk_id", ""):
                return True
    # Явный отказ тоже должен показать источники, если хиты были найдены.
    return bool(hits)


def goal_in_memory(memory: TaskMemory, expected: str) -> bool:
    return memory.has_goal(expected)


def goal_in_text(text: str, expected: str) -> bool:
    hay = normalize_goal(text).lower()
    pin = normalize_goal(expected).lower()
    if not pin or not hay:
        return False
    if pin in hay:
        return True
    tokens = [part for part in pin.split() if len(part) >= 5]
    if not tokens:
        return False
    return sum(1 for part in tokens if part in hay) >= max(3, len(tokens) // 2)


def evaluate_followup(
    spec: dict[str, Any],
    *,
    original: str,
    restored: str,
    raw_hits: Sequence[Any],
    restored_hits: Sequence[Any],
    sources: Sequence[Any] | None,
    answer: str,
    displayed_sources: bool,
) -> dict[str, Any]:
    raw_found = needed_chunk_found(raw_hits, spec)
    restored_found = needed_chunk_found(restored_hits, spec)
    has_sources = bool(displayed_sources) and (
        sources_present(sources, restored_hits) or "источник" in (answer or "").lower()
    )
    return {
        "id": spec.get("id"),
        "original": original,
        "restored": restored,
        "expected_question": spec.get("expected_question") or "",
        "source_doc": spec.get("source_doc") or "",
        "chunk_found_raw": raw_found,
        "chunk_found_restored": restored_found,
        "has_sources": has_sources,
        "raw_hit_count": len(list(raw_hits or [])),
        "restored_hit_count": len(list(restored_hits or [])),
    }


def summarize_followups(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    items = list(rows or [])
    total = len(items)
    return {
        "total": total,
        "chunk_found_raw": sum(1 for item in items if item.get("chunk_found_raw")),
        "chunk_found_restored": sum(1 for item in items if item.get("chunk_found_restored")),
        "has_sources": sum(1 for item in items if item.get("has_sources")),
    }
