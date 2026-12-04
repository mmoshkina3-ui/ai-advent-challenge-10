"""Параметры мини-чата дня 25. Индекс по умолчанию — как в дне 24."""

from __future__ import annotations

# Индекс по умолчанию: в дне 23 полный пайплайн дал 10/10 на обоих,
# меньше мусора было у фиксированной нарезки — её же брал день 24.
# Переключатель: check_chat.py --index structural, chat.py --index structural.
INDEX_NAMES = ("fixed", "structural")
DEFAULT_INDEX = "fixed"
DEFAULT_MODE = "full"

CHAT_MODEL = "deepseek-flash"
CHAT_TEMPERATURE = 0.0
REQUEST_TIMEOUT = 90
MAX_RETRIES = 4
API_URL = "https://api.deepseek.com/chat/completions"

HISTORY_TURNS = 16
MAX_REWRITE_CHARS = 500

REFUSAL_ANSWER = (
    "Не знаю. В найденном контексте нет достаточно релевантных фрагментов. "
    "Уточните вопрос или укажите документ и раздел."
)
