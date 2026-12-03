"""Явные параметры grounded-RAG дня 24. Порог не подгоняется под таблицу."""

from __future__ import annotations

# Индекс по умолчанию: в дне 23 полный пайплайн дал 10/10 на обоих,
# меньше мусора было у фиксированной нарезки — её и берём.
# Переключатель: check_cite.py --index structural и GroundedAgent(strategy=...).
INDEX_NAMES = ("fixed", "structural")
DEFAULT_INDEX = "fixed"
DEFAULT_MODE = "full"

# Тот же принцип, что SCORE_THRESHOLD дня 23: косинус ниже 0.45 — слабый хит.
# Хит остаётся достаточным, если он пришёл из лексического поиска и уже
# прошёл гибридный фильтр дня 23 (редкий токен может иметь низкий косинус).
WEAK_CONTEXT_THRESHOLD = 0.45

CHAT_MODEL = "deepseek-flash"
CHAT_TEMPERATURE = 0.0
REQUEST_TIMEOUT = 90
MAX_RETRIES = 4
API_URL = "https://api.deepseek.com/chat/completions"

REFUSAL_ANSWER = (
    "Не знаю. В найденном контексте нет достаточно релевантных фрагментов. "
    "Уточните вопрос или укажите документ и раздел."
)
