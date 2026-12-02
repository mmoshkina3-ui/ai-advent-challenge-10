"""Переформулировка вопроса пользователя в поисковый запрос."""

from __future__ import annotations

from lexical import identifier_tokens, tokenize
from settings import MAX_REWRITE_CHARS

REWRITE_SYSTEM = (
    "Ты переписываешь вопрос пользователя в поисковый запрос по учебной базе "
    "документов (статьи, PDF и исходный код). Верни только один короткий запрос: "
    "ключевые слова, имена функций, коды ошибок, номера версий и идентификаторы. "
    "Точные маркеры, dunder-имена вроде __empty__, имена функций, коды ошибок и "
    "номера версий из вопроса копируй дословно, не выбрасывай и не заменяй. "
    "Не отвечай на вопрос, не объясняй и не добавляй кавычки или префикс."
)

_PREFIXES = (
    "запрос:",
    "поисковый запрос:",
    "query:",
    "search query:",
    "переформулировка:",
)


def build_rewrite_messages(question: str) -> list[dict[str, str]]:
    user = (
        "Перепиши вопрос в поисковый запрос. Только текст запроса, без ответа. "
        "Сохрани точные идентификаторы, маркеры, имена функций, коды и версии из вопроса.\n\n"
        f"Вопрос: {question}"
    )
    return [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": user},
    ]


def parse_rewrite(raw: str, fallback: str, *, max_chars: int = MAX_REWRITE_CHARS) -> str:
    """Берёт первую строку ответа модели. Пустой или слишком длинный текст заменяется исходным вопросом."""
    if not fallback.strip():
        raise ValueError("fallback не может быть пустым")
    text = (raw or "").strip()
    if not text:
        return fallback
    line = ""
    for item in text.splitlines():
        candidate = item.strip()
        if candidate:
            line = candidate
            break
    if not line:
        return fallback
    stripped = line.strip("«»\"'`“”")
    lowered = stripped.lower()
    for prefix in _PREFIXES:
        if lowered.startswith(prefix):
            stripped = stripped[len(prefix) :].strip().strip("«»\"'`“”")
            break
    if not stripped or len(stripped) > max_chars:
        return fallback
    return stripped


def merge_search_queries(original: str, rewritten: str | None) -> str:
    """Объединяет исходный вопрос и переформулировку, не теряя точные токены."""
    base = (original or "").strip()
    extra = (rewritten or "").strip()
    if not extra or extra == base:
        return base
    present = set(tokenize(extra))
    missing = [token for token in identifier_tokens(base) if token not in present]
    if missing:
        return f"{extra} {' '.join(missing)} {base}"
    return f"{extra} {base}"
