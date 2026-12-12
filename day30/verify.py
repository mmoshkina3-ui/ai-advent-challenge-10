"""Проверка ответа модели. Маршрут отсюда не выбирается.

Провал: нет JSON, пустой или обрезанный ответ, нет дословной цитаты,
отказ «не знаю» там, где ответ должен быть, или в ответе нет ожидаемого факта.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

# Те же формулировки отказа, что в day24/refuse.py. День 24 не правим, список скопирован.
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

_QUOTE_MAP = {
    "«": '"',
    "»": '"',
    "“": '"',
    "”": '"',
    "„": '"',
    "‟": '"',
    "‹": "'",
    "›": "'",
    "‘": "'",
    "’": "'",
    "`": "'",
    "´": "'",
}


@dataclass
class Verdict:
    ok: bool
    errors: list[str]
    answer: str
    unknown: bool | None
    data: dict[str, Any] | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "answer": self.answer,
            "unknown": self.unknown,
        }


def normalize_cite(text: str) -> str:
    value = text or ""
    for src, dst in _QUOTE_MAP.items():
        value = value.replace(src, dst)
    value = value.replace("\u00a0", " ").replace("\u202f", " ").replace("\ufeff", "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def quote_in_text(quote: str, chunk_text: str) -> bool:
    pin = normalize_cite(quote)
    if not pin:
        return False
    return pin in normalize_cite(chunk_text)


def is_refusal(answer: str) -> bool:
    collapsed = re.sub(r"\s+", " ", (answer or "").strip().lower().replace("ё", "е"))
    if not collapsed:
        return False
    return any(marker in collapsed for marker in REFUSAL_MARKERS)


def is_truncated(answer: str, done_reason: str = "") -> bool:
    if (done_reason or "") in {"length", "max_tokens"}:
        return True
    text = (answer or "").rstrip()
    return text.endswith("...") or text.endswith("…")


def contains_token(answer: str, token: str) -> bool:
    if not token:
        return False
    if token.isdigit():
        return re.search(rf"(?<!\d){re.escape(token)}(?!\d)", answer or "") is not None
    return token in (answer or "")


def extract_object(raw: str) -> dict[str, Any] | None:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escape = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(text[start : index + 1])
                except json.JSONDecodeError:
                    return None
                return data if isinstance(data, dict) else None
    return None


def _hits_by_id(hits: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for hit in hits:
        chunk_id = str(hit.get("chunk_id") or "")
        if chunk_id:
            found[chunk_id] = hit
    return found


def _same_source(left: str, right: str) -> bool:
    a = (left or "").replace("\\", "/").strip()
    b = (right or "").replace("\\", "/").strip()
    if not a or not b:
        return False
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def verify(
    raw: str,
    spec: dict[str, Any],
    hits: list[dict[str, Any]] | None = None,
    *,
    done_reason: str = "",
) -> Verdict:
    rows = list(hits or [])
    expect = spec.get("expect") or "structural"
    require_quotes = bool(spec.get("require_quotes"))
    data = extract_object(raw)
    errors: list[str] = []
    if data is None:
        return Verdict(False, ["JSON не разобран"], "", None, None)
    for name in ("answer", "unknown", "sources", "quotes"):
        if name not in data:
            errors.append(f"нет поля {name}")
    if errors:
        return Verdict(False, errors, "", None, data)
    answer = data.get("answer")
    if not isinstance(answer, str):
        errors.append("answer не строка")
        answer = ""
    answer = str(answer)
    unknown = data.get("unknown")
    if not isinstance(unknown, bool):
        errors.append("unknown должен быть true или false")
        unknown = None
    if not isinstance(data.get("sources"), list):
        errors.append("sources должен быть списком")
    if not isinstance(data.get("quotes"), list):
        errors.append("quotes должен быть списком")
    if not answer.strip():
        errors.append("пустой ответ")
    elif is_truncated(answer, done_reason):
        errors.append("ответ обрезан")
    if errors:
        return Verdict(False, errors, answer.strip(), unknown if isinstance(unknown, bool) else None, data)

    if expect == "refusal":
        if not is_refusal(answer):
            errors.append("нет отказа «не знаю», хотя ответа в материалах нет")
        if data["quotes"]:
            errors.append("отказ, но quotes не пуст")
        return Verdict(not errors, errors, answer.strip(), bool(unknown), data)

    if expect in {"answer", "number", "structural"} and unknown is True:
        if expect == "structural" and is_refusal(answer):
            return Verdict(True, [], answer.strip(), True, data)
        errors.append("отказ «не знаю» там, где ответ должен быть")

    if expect == "number":
        number = str(spec.get("number") if spec.get("number") is not None else "")
        if number and not contains_token(answer, number):
            errors.append(f"в ответе нет числа {number}")
        if is_refusal(answer):
            errors.append("отказ вместо числа")
        return Verdict(not errors, errors, answer.strip(), bool(unknown), data)

    must = [str(item) for item in (spec.get("must") or [])]
    for token in must:
        if not contains_token(answer, token):
            errors.append(f"в ответе нет «{token}»")
    for group in spec.get("any_of") or []:
        options = [str(item) for item in group]
        if options and not any(contains_token(answer, item) for item in options):
            errors.append("в ответе нет ни одного из: " + ", ".join(options))

    if is_refusal(answer) and expect == "answer":
        errors.append("отказ «не знаю» там, где ответ должен быть")

    quotes = data["quotes"]
    if require_quotes and unknown is False:
        if not quotes:
            errors.append("нет дословной цитаты")
        known = _hits_by_id(rows)
        if not known:
            errors.append("нет фрагментов, цитату сверить нельзя")
        for index, item in enumerate(quotes):
            if not isinstance(item, dict):
                errors.append(f"quotes[{index}] не объект")
                continue
            text = str(item.get("text") or "")
            chunk_id = str(item.get("chunk_id") or "")
            source = str(item.get("source") or "")
            if not text.strip():
                errors.append(f"quotes[{index}] пустой")
                continue
            hit = known.get(chunk_id)
            if hit is None:
                errors.append(f"quotes[{index}] chunk_id нет среди фрагментов")
                continue
            if not _same_source(source, str(hit.get("source") or "")):
                errors.append(f"quotes[{index}] source не совпадает с фрагментом")
            chunk_text = str(hit.get("text") or hit.get("preview") or "")
            if not quote_in_text(text, chunk_text):
                errors.append(f"quotes[{index}] нет дословно во фрагменте")
    return Verdict(not errors, errors, answer.strip(), bool(unknown), data)
