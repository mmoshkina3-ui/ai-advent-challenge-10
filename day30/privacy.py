"""Признаки личных и внутренних данных. Это код, не просьба к модели.

Срабатывание любого признака запрещает отправку запроса в облако,
даже если проверка ответа не прошла.
Данные в вопросах дня 30 вымышленные.
"""

from __future__ import annotations

import re

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"(?:\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}")
PASSPORT = re.compile(r"паспорт\w*", re.IGNORECASE)
INN = re.compile(r"\bинн\b", re.IGNORECASE)
SNILS = re.compile(r"\bснилс\b|\d{3}-\d{3}-\d{3}\s\d{2}", re.IGNORECASE)
CARD = re.compile(r"\b(?:\d{4}[\s\-]){3}\d{4}\b")
API_KEY = re.compile(
    r"\bsk-[A-Za-z0-9_\-]{8,}\b|api[_-]?key\s*[:=]|\bbearer\s+[A-Za-z0-9._\-]{8,}",
    re.IGNORECASE,
)

# Короткие словесные метки. Ищем по нижнему регистру, буква ё приведена к е.
MARKERS = (
    "конфиденциально",
    "внутренний документ",
    "персональные данные",
    "не для облака",
)

_LABELS = (
    ("email", EMAIL),
    ("телефон", PHONE),
    ("паспорт", PASSPORT),
    ("инн", INN),
    ("снилс", SNILS),
    ("карта", CARD),
    ("ключ или bearer", API_KEY),
)


def _fold(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def detect_private(text: str) -> list[str]:
    """Имена сработавших признаков. Пустой список: запрос не считаем приватным."""
    raw = text or ""
    found: list[str] = []
    for label, pattern in _LABELS:
        if pattern.search(raw):
            found.append(label)
    folded = _fold(raw)
    for marker in MARKERS:
        if marker in folded:
            found.append(marker)
    return found


def is_private(text: str) -> bool:
    return bool(detect_private(text))
