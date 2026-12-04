"""Восстановление полного вопроса из истории диалога.

Неполный follow-up («а как это настроить?», «а в проде так же?») нельзя
отправлять в поиск как есть: в фразе нет предмета. Сначала модель (или
детерминированный запасной шаг) собирает самостоятельный вопрос, сохраняя
точные токены исходной реплики.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from settings import HISTORY_TURNS, MAX_REWRITE_CHARS

RESTORE_SYSTEM = (
    "Ты восстанавливаешь полный самостоятельный вопрос по учебной базе документов. "
    "На вход дана история диалога и последняя реплика пользователя. "
    "Если реплика уже содержит предмет и её можно искать как есть — верни её почти дословно. "
    "Если реплика опирается на предыдущие сообщения "
    "(«а как это настроить?», «а в проде так же?», «а какие id он нашёл?») — "
    "собери короткий полный вопрос (одно-два предложения), явно назвав предмет, имена, функции, "
    "маркеры и факты из истории. "
    "Точные маркеры, dunder-имена, имена функций, коды ошибок, номера версий и идентификаторы "
    "из истории и реплики копируй дословно, не заменяй описанием. "
    "Не отвечай на вопрос и не добавляй факты, которых нет в истории или в реплике. "
    'Верни строго JSON вида {"standalone_question": "...", "is_followup": true}.'
)

FOLLOWUP_HINTS = (
    "а как ",
    "а что ",
    "а в ",
    "а у ",
    "а по ",
    "а после",
    "а тогда",
    "а это ",
    "а эти ",
    "а этот ",
    "а эта ",
    "а какие ",
    "а какой ",
    "а какая ",
    "а каким ",
    "а сколько ",
    "а где ",
    "а почему ",
    "а зачем ",
    "а можно ",
    "а будет ",
    "а есть ",
    "а он ",
    "а она ",
    "а они ",
    "а его ",
    "а её ",
    "а их ",
    "а там ",
    "а тут ",
    "а того ",
    "а этого ",
    "как это ",
    "что с ним",
    "что с ней",
    "то же самое",
    "в проде",
    "а вызывается",
    "а сохраняется",
    "а попадает",
)

PRONOUNS = {
    "это",
    "этот",
    "эта",
    "эти",
    "того",
    "этот",
    "него",
    "неё",
    "них",
    "он",
    "она",
    "они",
    "его",
    "её",
    "их",
    "там",
    "тогда",
    "такой",
    "такая",
    "такие",
    "ней",
    "ним",
    "ними",
}

IDENTIFIER_RE = re.compile(
    r"(?:[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+|[A-Za-z_][A-Za-z0-9_]{2,}|"
    r"__[A-Za-z0-9_]+__|[A-Z]{2,}(?:-[A-Z0-9]+)+|"
    r"\d+(?:\.\d+)+|[A-Za-z]+-\d+|`[^`]+`)",
)


@dataclass(frozen=True)
class RestoredQuery:
    original: str
    restored: str
    is_followup: bool
    source: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "original": self.original,
            "restored": self.restored,
            "is_followup": self.is_followup,
            "source": self.source,
        }


def looks_incomplete(text: str) -> bool:
    value = (text or "").strip().lower()
    if not value:
        return False
    compact = re.sub(r"\s+", " ", value)
    if any(compact.startswith(hint) or f" {hint}" in f" {compact}" for hint in FOLLOWUP_HINTS):
        return True
    tokens = re.findall(r"[a-zа-яё0-9_]+", compact, flags=re.IGNORECASE)
    if tokens and tokens[0] in PRONOUNS:
        return True
    if len(tokens) <= 6 and any(token in PRONOUNS for token in tokens):
        return True
    return False


def identifier_tokens(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in IDENTIFIER_RE.findall(text or ""):
        token = match.strip("`")
        key = token.lower()
        if key and key not in seen:
            seen.add(key)
            found.append(token)
    return found


def merge_exact_tokens(original: str, restored: str) -> str:
    base = (restored or "").strip() or (original or "").strip()
    missing = [token for token in identifier_tokens(original) if token.lower() not in base.lower()]
    if not missing:
        return base
    return f"{base} {' '.join(missing)}".strip()


def recent_context_text(history: Sequence[dict[str, Any]], *, last_n: int = 4) -> str:
    """Последние пользовательские и ассистентские реплики, откуда можно взять точные имена."""
    parts: list[str] = []
    for item in list(history or [])[-last_n:]:
        parts.append(str(item.get("content") or ""))
        parts.append(str(item.get("restored_question") or ""))
        parts.append(str(item.get("answer") or ""))
    return " ".join(part for part in parts if part)


def merge_history_tokens(original: str, restored: str, history: Sequence[dict[str, Any]]) -> str:
    """Дописывает в восстановленный вопрос точные токены из исходной фразы и недавней истории."""
    base = merge_exact_tokens(original, restored)
    context = recent_context_text(history)
    if not context:
        return base
    missing = [token for token in identifier_tokens(context) if token.lower() not in base.lower()]
    if not missing:
        return base
    return f"{base} {' '.join(missing[:12])}".strip()


def format_history(history: Sequence[dict[str, Any]], *, limit: int = HISTORY_TURNS) -> str:
    rows = list(history or [])[-limit:]
    if not rows:
        return "(истории пока нет)"
    lines: list[str] = []
    for item in rows:
        role = item.get("role") or "user"
        content = (item.get("content") or item.get("text") or "").strip()
        if not content:
            continue
        label = "пользователь" if role == "user" else "ассистент"
        lines.append(f"{label}: {content}")
    return "\n".join(lines) or "(истории пока нет)"


def build_restore_messages(
    question: str,
    history: Sequence[dict[str, Any]],
) -> list[dict[str, str]]:
    user = (
        "История диалога:\n"
        f"{format_history(history)}\n\n"
        f"Последняя реплика пользователя: {question}\n\n"
        "Верни JSON с полным самостоятельным вопросом. "
        "Если реплика неполная, назови предмет из истории явно."
    )
    return [
        {"role": "system", "content": RESTORE_SYSTEM},
        {"role": "user", "content": user},
    ]


def _extract_json(text: str) -> dict[str, Any] | None:
    value = (text or "").strip()
    if value.startswith("```"):
        lines = value.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        value = "\n".join(lines).strip()
    candidates = [value]
    start, end = value.find("{"), value.rfind("}")
    if start != -1 and end > start:
        candidates.append(value[start : end + 1])
    for item in candidates:
        try:
            data = json.loads(item)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def parse_restore(raw: str, original: str) -> tuple[str, bool]:
    fallback = (original or "").strip()
    if not fallback:
        raise ValueError("исходная реплика не может быть пустой")
    data = _extract_json(raw)
    text = ""
    is_followup = looks_incomplete(fallback)
    if data:
        text = str(data.get("standalone_question") or data.get("question") or "").strip()
        flag = data.get("is_followup")
        if isinstance(flag, bool):
            is_followup = flag
    if not text:
        text = fallback
    if len(text) > MAX_REWRITE_CHARS:
        text = fallback
    return merge_exact_tokens(fallback, text), is_followup


def deterministic_restore(question: str, history: Sequence[dict[str, Any]]) -> str:
    """Запасной шаг без модели: к неполной фразе добавляется последний предмет из истории."""
    original = (question or "").strip()
    if not original or not looks_incomplete(original):
        return original
    subject = ""
    for item in reversed(list(history or [])):
        if item.get("role") != "user":
            continue
        content = (item.get("content") or "").strip()
        if content and not looks_incomplete(content):
            subject = content
            break
    if not subject:
        return original
    merged = f"{original} (предмет из предыдущей реплики: {subject})"
    return merge_exact_tokens(original, merged)


def restore_question(
    question: str,
    history: Sequence[dict[str, Any]],
    complete: Callable[[list[dict[str, str]]], str] | None = None,
) -> RestoredQuery:
    original = (question or "").strip()
    if not original:
        raise ValueError("вопрос не может быть пустым")
    if complete is None:
        restored = deterministic_restore(original, history)
        return RestoredQuery(
            original=original,
            restored=restored,
            is_followup=looks_incomplete(original) or restored != original,
            source="deterministic",
        )
    raw = complete(build_restore_messages(original, history))
    restored, is_followup = parse_restore(raw, original)
    if looks_incomplete(original) and restored == original:
        restored = deterministic_restore(original, history)
        return RestoredQuery(
            original=original,
            restored=restored,
            is_followup=True,
            source="deterministic-fallback",
        )
    if looks_incomplete(original):
        is_followup = True
    return RestoredQuery(
        original=original,
        restored=restored,
        is_followup=is_followup,
        source="model",
    )
