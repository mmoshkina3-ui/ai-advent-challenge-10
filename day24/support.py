"""Программная проверка: факты ответа опираются на цитаты, а не только «на глаз»."""

from __future__ import annotations

import re
from typing import Any, Sequence

from cite import normalize_cite
from parse import Quote
from refuse import is_refusal


STOPWORDS = {
    "этот",
    "этого",
    "эта",
    "эти",
    "тот",
    "если",
    "когда",
    "только",
    "также",
    "после",
    "перед",
    "между",
    "через",
    "может",
    "можно",
    "нужно",
    "будет",
    "были",
    "было",
    "есть",
    "быть",
    "или",
    "для",
    "при",
    "как",
    "что",
    "это",
    "the",
    "and",
    "for",
    "from",
    "with",
    "that",
}

# Идентификаторы, версии, числа, snake_case и имена через дефис/точку.
FACT_RE = re.compile(
    r"__\w+__"
    r"|[A-Za-z][A-Za-z0-9_]*:[A-Za-z0-9_./+-]+"
    r"|[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+"
    r"|[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+"
    r"|[a-z][a-z0-9]*(?:_[a-z0-9]+)+"
    r"|[A-Z]{2,}(?:-[A-Z0-9]+)+"
    r"|\d+(?:[.,]\d+)+"
    r"|\d{3,}"
)


def extract_fact_tokens(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in FACT_RE.finditer(text or ""):
        token = match.group(0)
        key = token.lower()
        if key in seen or key in STOPWORDS:
            continue
        seen.add(key)
        found.append(token)
    return found


def _quote_blob(quotes: Sequence[Quote | dict[str, Any] | str]) -> str:
    parts: list[str] = []
    for item in quotes:
        if isinstance(item, Quote):
            parts.append(item.text)
        elif isinstance(item, dict):
            parts.append(str(item.get("text") or item.get("quote") or ""))
        else:
            parts.append(str(item))
    return "\n".join(parts)


def _contains(hay: str, needle: str) -> bool:
    pin = normalize_cite(needle)
    if not pin:
        return True
    blob = normalize_cite(hay)
    if pin in blob:
        return True
    # Числа в ответе могут быть 97.5 при цитате 97,5 — это тот же факт.
    compact_pin = pin.replace(" ", "").replace(",", ".")
    compact_hay = blob.replace(" ", "").replace(",", ".")
    if compact_pin and compact_pin in compact_hay:
        return True
    return pin.lower() in blob.lower() and not any(char.isalpha() for char in pin if char.isascii())


def _is_required_fact(token: str, spec: dict[str, Any] | None) -> bool:
    if not spec:
        return False
    required = list(spec.get("must") or []) + list(spec.get("words") or [])
    return any(_contains(item, token) or _contains(token, item) for item in required if item)


def fact_tokens_for_answer(answer: str, spec: dict[str, Any] | None = None) -> list[str]:
    """Факты ответа, которые должны найтись в цитатах.

    Обязательные must/words всегда проверяются. Идентификаторы и числа из
    ответа тоже, кроме тех, что просто повторяют формулировку вопроса:
    это не новое утверждение. Синонимы из any_of в цитате не требуются
    дословно — достаточно, чтобы обязательные факты и новые токены ответа
    были в цитатах.
    """
    tokens = extract_fact_tokens(answer)
    if spec:
        for needle in list(spec.get("must") or []) + list(spec.get("words") or []):
            if needle and _contains(answer, needle) and needle not in tokens:
                tokens.append(needle)
    question = (spec or {}).get("question") or ""
    kept: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        if question and _contains(question, token) and not _is_required_fact(token, spec):
            continue
        kept.append(token)
    return kept


def answer_supported_by_quotes(
    answer: str,
    quotes: Sequence[Quote | dict[str, Any] | str],
    spec: dict[str, Any] | None = None,
) -> bool:
    """Смысл сходится, если фактические токены ответа встречаются в цитатах."""
    if is_refusal(answer):
        return False
    blob = _quote_blob(quotes)
    if not blob.strip():
        return False
    tokens = fact_tokens_for_answer(answer, spec)
    if not tokens:
        words = [
            word
            for word in re.findall(r"[A-Za-zА-Яа-яЁё]{5,}", answer or "")
            if word.lower() not in STOPWORDS
        ]
        if not words:
            return False
        return any(_contains(blob, word) for word in words)
    return all(_contains(blob, token) for token in tokens)
