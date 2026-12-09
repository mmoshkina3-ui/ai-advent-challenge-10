"""Строгий JSON ответа и проверка по найденным чанкам.

Ollama может получить эту схему в поле format. Проверка ниже всё равно
выполняется у нас: схема на сервере не заменяет сверку цитаты с чанком.
"""

from __future__ import annotations

from typing import Any

import bridge

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "unknown": {
            "type": "boolean",
            "description": "true, если во фрагментах нет ответа и нужно сказать, что не знаешь",
        },
        "sources": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "section": {"type": "string"},
                    "chunk_id": {"type": "string"},
                },
                "required": ["source", "section", "chunk_id"],
            },
        },
        "quotes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "chunk_id": {"type": "string"},
                    "source": {"type": "string"},
                },
                "required": ["text", "chunk_id", "source"],
            },
        },
    },
    "required": ["answer", "unknown", "sources", "quotes"],
}

_REQUIRED = ("answer", "unknown", "sources", "quotes")


def extract_object(raw: str) -> dict[str, Any] | None:
    return bridge.load_core()["parse"].extract_json_object(raw or "")


def context_fit(prompt_eval_count: int | None, num_ctx: int | None) -> str:
    """Сравнение с num_ctx по числам Ollama.

    prompt_eval_count меньше окна: промпт влез.
    Больше или равно: Ollama могла обрезать начало, это уже не полный промпт.
    Пустые числа не считаем за успех.
    """
    if not isinstance(prompt_eval_count, int) or prompt_eval_count <= 0:
        return "unknown"
    if not isinstance(num_ctx, int) or num_ctx <= 0:
        return "unknown"
    if prompt_eval_count >= num_ctx:
        return "overflow"
    return "fit"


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


def validate_answer(raw: str, hits: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, list[str]]:
    """Возвращает разобранный объект и список ошибок. Пустой список: ответ принят."""
    data = extract_object(raw)
    if not isinstance(data, dict):
        return None, ["JSON не разобран"]
    errors: list[str] = []
    for name in _REQUIRED:
        if name not in data:
            errors.append(f"нет поля {name}")
    if errors:
        return data, errors
    if not isinstance(data.get("answer"), str) or not str(data.get("answer")).strip():
        errors.append("answer пустой")
    if not isinstance(data.get("unknown"), bool):
        errors.append("unknown должен быть true или false")
    if not isinstance(data.get("sources"), list):
        errors.append("sources должен быть списком")
    if not isinstance(data.get("quotes"), list):
        errors.append("quotes должен быть списком")
    if errors:
        return data, errors

    known = _hits_by_id(hits)
    cite = bridge.load_core()["cite"]
    sources = data["sources"]
    quotes = data["quotes"]
    for index, item in enumerate(sources):
        if not isinstance(item, dict):
            errors.append(f"sources[{index}] не объект")
            continue
        for field in ("source", "section", "chunk_id"):
            if field not in item or not isinstance(item.get(field), str):
                errors.append(f"sources[{index}] нет строки {field}")
        chunk_id = str(item.get("chunk_id") or "")
        hit = known.get(chunk_id)
        if hit is None:
            errors.append(f"sources[{index}].chunk_id нет среди найденных чанков")
            continue
        if not _same_source(str(item.get("source") or ""), str(hit.get("source") or "")):
            errors.append(f"sources[{index}].source не совпадает с чанком {chunk_id}")
        section = str(item.get("section") or "")
        hit_section = str(hit.get("section") or "")
        if section.strip() != hit_section.strip():
            errors.append(f"sources[{index}].section не совпадает с чанком {chunk_id}")

    for index, item in enumerate(quotes):
        if not isinstance(item, dict):
            errors.append(f"quotes[{index}] не объект")
            continue
        for field in ("text", "chunk_id", "source"):
            if field not in item or not isinstance(item.get(field), str):
                errors.append(f"quotes[{index}] нет строки {field}")
        text = str(item.get("text") or "")
        chunk_id = str(item.get("chunk_id") or "")
        if not text.strip():
            errors.append(f"quotes[{index}].text пустой")
            continue
        hit = known.get(chunk_id)
        if hit is None:
            errors.append(f"quotes[{index}].chunk_id нет среди найденных чанков")
            continue
        if not _same_source(str(item.get("source") or ""), str(hit.get("source") or "")):
            errors.append(f"quotes[{index}].source не совпадает с чанком {chunk_id}")
        chunk_text = str(hit.get("text") or hit.get("preview") or "")
        if not cite.quote_in_text(text, chunk_text):
            errors.append(f"quotes[{index}].text нет дословно в чанке {chunk_id}")

    unknown = data.get("unknown")
    answer = str(data.get("answer") or "")
    refusal = bridge.load_core()["refuse"].is_refusal(answer)
    if unknown is True and not refusal:
        errors.append("unknown=true, но в answer нет формулировки «не знаю»")
    if unknown is False:
        if not sources:
            errors.append("unknown=false, но sources пуст")
        if not quotes:
            errors.append("unknown=false, но quotes пуст")
    return data, errors
