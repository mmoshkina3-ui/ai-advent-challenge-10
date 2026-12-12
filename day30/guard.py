"""Проверка, что секрет облака не попал в то, что видит браузер."""

from __future__ import annotations

import json
from typing import Any


def leak_places(blob: str, secret: str) -> list[str]:
    """Куда делась секретная строка. Пустой список: в этом тексте её нет."""
    if not secret:
        return ["секрет для проверки пустой"]
    found: list[str] = []
    if secret in (blob or ""):
        found.append("строка ключа")
    bearer = f"Bearer {secret}"
    if bearer in (blob or ""):
        found.append("заголовок Bearer")
    return found


def leak_in_json(payload: Any, secret: str) -> list[str]:
    try:
        blob = json.dumps(payload, ensure_ascii=False)
    except TypeError:
        blob = str(payload)
    found = leak_places(blob, secret)
    if isinstance(payload, dict):
        for key in payload:
            lowered = str(key).lower()
            if lowered in {"api_key", "authorization", "deepseek_api_key"}:
                found.append(f"поле {key}")
    return found
