"""Пороги правила и тариф. Решение о маршруте живёт в policy.py, не в промпте."""

from __future__ import annotations

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:3b"
CLOUD_MODEL = "deepseek-flash"
CLOUD_URL = "https://api.deepseek.com/chat/completions"
CLOUD_HOST = "api.deepseek.com"
CLOUD_PORT = 443

# Страница и прокси. Слушаем только localhost, чтобы ключ не торчал в сеть.
APP_HOST = "127.0.0.1"
APP_PORT = 8770

# Длинный запрос: текст пользователя не короче этого числа символов.
LONG_CHARS = 3500
# Сложный запрос: сумма баллов в policy.complexity не ниже этого порога.
COMPLEX_MIN_SCORE = 2

# Окно локальной модели. Промпты RAG дня 28 были около 2 тысяч токенов.
# 8192 вмещает и их, и длинный журнал офлайн-прогона.
DEFAULT_NUM_CTX = 8192
NUM_PREDICT = 512
TEMPERATURE = 0.0
SEED = 1
LOCAL_TIMEOUT = 300
CLOUD_TIMEOUT = 120
CLOUD_MAX_TOKENS = 700

# Оценка «символы в токены», как CHARS_PER_TOKEN_ESTIMATE в day28/settings.py.
CHARS_PER_TOKEN_ESTIMATE = 2

# Обычные часы deepseek-flash, доллары за 1 токен.
# Источник: day05/compare_models.py, словарь PRICES["deepseek-flash"].
# Те же числа: day08/agent.py (PRICE_HIT, PRICE_MISS, PRICE_OUT)
# и формулировка в day08/report.md.
# Пиковый тариф DeepSeek в этих файлах не используется: он в два раза дороже.
PRICE_HIT = 0.003 / 1_000_000
PRICE_MISS = 0.15 / 1_000_000
PRICE_OUT = 0.60 / 1_000_000

PRICE_SOURCE = (
    "day05/compare_models.py, PRICES[deepseek-flash], обычные часы: "
    "попадание в кэш $0.003, промах $0.15, выход $0.60 за 1 миллион токенов. "
    "Те же PRICE_HIT, PRICE_MISS и PRICE_OUT в day08/agent.py. "
    "Текстом тариф записан в day08/report.md."
)
