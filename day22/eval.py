"""Проверка ответа и попадания нужного чанка, разбор ошибок.

Верный ответ: в тексте есть все строки из must, из каждой группы any_of —
хотя бы один вариант, и все words встречаются как отдельные токены
(регистр важен, чтобы id «mcp» не совпал с «MCP»).

При сравнении фрагментов запятая в числах приравнивается к точке (97,5 = 97.5),
пробелы между цифрами (разряды: 17 149) убираются, знаки : ; — – - становятся
пробелом, а звёздочки и обратные кавычки markdown снимаются. Так «**ошибок всего:** 1»
совпадает с «ошибок всего 1», а «17 149» — с «17149».

Нужный чанк найден, если все подстроки evidence встречаются в текстах чанков
из source_doc (можно в разных чанках одной выдачи). Если evidence пуст,
достаточно совпадения источника. Сравнение пути — по нормализованному
относительному пути или по имени файла.

Промах поиска: RAG-ответ неверен и нужного чанка в выдаче нет.
Промах генерации: RAG-ответ неверен, но нужный чанк в выдаче есть.
Если ответ верен, тип ошибки не ставится, даже когда чанк не нашёлся
(это отдельно учитывается в метрике поиска).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any


ERROR_RETRIEVAL = "retrieval"
ERROR_GENERATION = "generation"


def normalize_path(value: str) -> str:
    text = (value or "").replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def source_matches(hit_source: str, expected: str) -> bool:
    left = normalize_path(hit_source)
    right = normalize_path(expected)
    if not left or not right:
        return False
    if left == right:
        return True
    if left.endswith("/" + right) or right.endswith("/" + left):
        return True
    return Path(left).name == Path(right).name and Path(left).name != ""


def hit_field(hit: Any, name: str, default: str = "") -> str:
    if isinstance(hit, dict):
        value = hit.get(name, default)
    else:
        value = getattr(hit, name, default)
    return default if value is None else str(value)


def hit_text(hit: Any) -> str:
    return hit_field(hit, "text") or hit_field(hit, "preview")


def prepare(text: str) -> str:
    """Сравнение фрагментов: десятичная запятая, разряды и лёгкая пунктуация."""
    value = (text or "").replace(",", ".")
    for char in ":;,—–-":
        value = value.replace(char, " ")
    value = value.replace("*", "").replace("`", "")
    value = re.sub(r"(?<=\d)[ \u00a0\u202f]+(?=\d)", "", value)
    value = re.sub(r"\s+", " ", value)
    return value


def contains(text: str, needle: str, *, ignore_case: bool = False) -> bool:
    hay = prepare(text)
    pin = prepare(needle)
    if not pin:
        return True
    if ignore_case:
        return pin.lower() in hay.lower()
    return pin in hay


def has_word(text: str, word: str) -> bool:
    """Регистрозависимое вхождение слова целиком, не подстрока в другом токене."""
    if not word:
        return True
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])"
    return re.search(pattern, text or "") is not None


def answer_is_correct(answer: str, spec: dict[str, Any]) -> bool:
    text = answer or ""
    for needle in spec.get("must") or []:
        if not contains(text, needle):
            return False
    for group in spec.get("any_of") or []:
        if group and not any(contains(text, item, ignore_case=True) for item in group):
            return False
    for word in spec.get("words") or []:
        if not has_word(text, word):
            return False
    return True


def needed_chunk_found(hits: list[Any], spec: dict[str, Any]) -> bool:
    expected = spec.get("source_doc") or ""
    evidence = list(spec.get("evidence") or [])
    texts: list[str] = []
    for hit in hits or []:
        if source_matches(hit_field(hit, "source") or hit_field(hit, "file"), expected):
            texts.append(hit_text(hit))
    if not texts:
        return False
    if not evidence:
        return True
    blob = "\n".join(texts)
    return all(contains(blob, item) for item in evidence)


def classify_error(*, rag_correct: bool, chunk_found: bool) -> str | None:
    if rag_correct:
        return None
    if not chunk_found:
        return ERROR_RETRIEVAL
    return ERROR_GENERATION


def error_label(kind: str | None) -> str:
    if kind == ERROR_RETRIEVAL:
        return "промах поиска"
    if kind == ERROR_GENERATION:
        return "промах генерации"
    return ""


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    rag_correct = sum(1 for row in rows if row.get("rag_correct"))
    bare_correct = sum(1 for row in rows if row.get("bare_correct"))
    chunk_found = sum(1 for row in rows if row.get("chunk_found"))
    chunk_miss = total - chunk_found
    retrieval = sum(1 for row in rows if row.get("error") == ERROR_RETRIEVAL)
    generation = sum(1 for row in rows if row.get("error") == ERROR_GENERATION)
    return {
        "total": total,
        "bare_correct": bare_correct,
        "rag_correct": rag_correct,
        "chunk_found": chunk_found,
        "chunk_miss": chunk_miss,
        "retrieval_errors": retrieval,
        "generation_errors": generation,
    }
