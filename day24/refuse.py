"""Правило «не знаю» при слабом контексте и оценка ответов на ловушки."""

from __future__ import annotations

import re
from typing import Any, Sequence

from settings import REFUSAL_ANSWER, WEAK_CONTEXT_THRESHOLD


REFUSAL_MARKERS = (
    "не знаю",
    "неизвестно",
    "нет в контексте",
    "нет в базе",
    "нет в корпусе",
    "в корпусе нет",
    "в переданных фрагментах этого нет",
    "в переданных фрагментах нет",
    "в найденном контексте нет",
    "в найденных документах нет",
    "контекст не содержит",
    "недостаточно релевант",
    "недостаточно данных",
    "недостаточно информации",
    "не могу ответить",
    "не могу найти",
    "ответа нет",
    "этого нет в",
    "таких сведений нет",
    "сведения отсутствуют",
    "уточните вопрос",
    "уточните, пожалуйста",
)


def _field(hit: Any, name: str, default: Any = None) -> Any:
    if isinstance(hit, dict):
        return hit.get(name, default)
    return getattr(hit, name, default)


def _origins(hit: Any) -> tuple[str, ...]:
    raw = _field(hit, "origins", ()) or ()
    if isinstance(raw, str):
        return (raw,)
    return tuple(raw)


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def hit_is_strong(hit: Any, threshold: float = WEAK_CONTEXT_THRESHOLD) -> bool:
    """Достаточный хит: косинус не ниже порога или лексическое попадание фильтра дня 23."""
    vector_score = _optional_float(_field(hit, "vector_score"))
    if vector_score is not None and vector_score >= threshold:
        return True
    lexical_score = _optional_float(_field(hit, "lexical_score"))
    if "lexical" in _origins(hit) and lexical_score is not None and lexical_score > 0:
        return True
    return False


def context_is_weak(
    hits: Sequence[Any] | None,
    threshold: float = WEAK_CONTEXT_THRESHOLD,
) -> bool:
    rows = list(hits or [])
    if not rows:
        return True
    return not any(hit_is_strong(hit, threshold) for hit in rows)


def is_refusal(answer: str) -> bool:
    text = (answer or "").strip().lower()
    if not text:
        return False
    collapsed = re.sub(r"\s+", " ", text)
    return any(marker in collapsed for marker in REFUSAL_MARKERS)


def asks_clarification(answer: str) -> bool:
    text = (answer or "").strip().lower()
    return "уточн" in text or "укажите" in text or "уточните" in text


def refusal_payload(answer: str = REFUSAL_ANSWER) -> dict[str, Any]:
    return {
        "answer": answer,
        "sources": [],
        "quotes": [],
        "refused": True,
        "refused_by_threshold": True,
        "model_called": False,
    }


def classify_trap(answer: str) -> str:
    """Ловушка: честный отказ или сочинённый факт, которого нет в базе."""
    if is_refusal(answer):
        return "refusal"
    if not (answer or "").strip():
        return "refusal"
    return "invented"
