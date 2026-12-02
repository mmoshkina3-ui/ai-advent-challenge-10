"""Явные параметры поиска, фильтра и слияния дня 23."""

from __future__ import annotations

# Сколько кандидатов берём у каждого поисковика до фильтра и реранка.
TOP_K_BEFORE = 20
# Сколько чанков после фильтра уходит в контекст модели.
TOP_K_AFTER = 5
# Порог косинуса: ниже него чанк считается нерелевантным на пути «вектор + фильтр».
SCORE_THRESHOLD = 0.45
# Константа Reciprocal Rank Fusion (стандартное значение 60).
RRF_K = 60
# Параметры BM25 Окапи.
BM25_K1 = 1.5
BM25_B = 0.75
# Сколько кандидатов берёт лексический поиск до слияния.
LEXICAL_K = 20
# В гибридном фильтре лексический хит оставляем, если его BM25 не ниже
# этой доли от лучшего лексического балла в текущей выдаче.
LEXICAL_KEEP_RATIO = 0.5
# Надбавки эвристического реранка к базовому баллу (косинус или RRF).
OVERLAP_WEIGHT = 0.15
IDENTIFIER_WEIGHT = 0.10
# Переформулировка длиннее этого считается сбоем, берём исходный вопрос.
MAX_REWRITE_CHARS = 500

SEARCH_MODES = ("vector", "vector_filter", "hybrid", "rewrite")
GENERATION_MODES = ("vector", "full")
INDEX_NAMES = ("fixed", "structural")
DEFAULT_INDEX = "structural"
DEFAULT_MODE = "full"

CHAT_MODEL = "deepseek-flash"
CHAT_TEMPERATURE = 0.0
