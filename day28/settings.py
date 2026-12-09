"""Параметры локального RAG. Облачный ключ локальному пути не нужен."""

from __future__ import annotations

# Тот же индекс, что день 24 берёт по умолчанию: фиксированная нарезка дня 21.
INDEX_NAMES = ("fixed", "structural")
DEFAULT_INDEX = "fixed"
# Полный конвейер дня 23 (вектор + BM25 + фильтр + реранк).
# Переформулировку в этот режим добавляет только вызывающий код, см. report.md.
DEFAULT_MODE = "full"

# Порог слабого контекста совпадает с днём 24. check_local сверяет число с day24.settings.
WEAK_CONTEXT_THRESHOLD = 0.45

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:3b"
# Если OLLAMA_NUM_CTX пуст, check_local берёт context_length из карточки модели.
FALLBACK_NUM_CTX = 4096
NUM_PREDICT = 768
TEMPERATURE = 0.0
SEED = 1
REQUEST_TIMEOUT = 300
KEEP_ALIVE = "30m"

# Первая попытка плюс две пересдачи. Больше модель не дёргаем.
MAX_ATTEMPTS = 3

# Урезание контекста. Полный список чанков дня 23 и так короткий (до 7),
# поэтому окно уже, чем KEEP_LAST=6 у сообщений дня 10.
CONTEXT_STRATEGIES = ("full", "sliding", "facts", "summary", "auto")
DEFAULT_REDUCED = "facts"
SLIDING_K = 2
FACTS_MAX_CHUNKS = 4
FACTS_MAX_SENTENCES = 2
SUMMARY_MAX_CHARS = 900
# Грубая оценка до вызова: авто-режим решает, слать ли полный текст.
# Официальное «влезло / не влезло» считается по prompt_eval_count, не по этой оценке.
CHARS_PER_TOKEN_ESTIMATE = 2
AUTO_PROMPT_FRACTION = 0.7

CLOUD_MODEL = "deepseek-flash"
