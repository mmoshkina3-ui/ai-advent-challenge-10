"""Московское время с тем же fallback UTC+3, что в day21/store.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    MOSCOW = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:
    MOSCOW = timezone(timedelta(hours=3), name="Europe/Moscow")


def now_moscow() -> str:
    return datetime.now(MOSCOW).isoformat(timespec="seconds")
