"""Матрица дня 29 и правило выбора. Числа качества здесь не задаются.

Теги сверены со страницей библиотеки Ollama:
https://ollama.com/library/qwen2.5/tags
Короткий тег qwen2.5:3b совпадает с qwen2.5:3b-instruct-q4_K_M
(digest 357c53fb659c). То же для 0.5b (a8b0c5157701) и 7b (845dbda0ea48).
"""

from __future__ import annotations

LIBRARY_URL = "https://ollama.com/library/qwen2.5/tags"

# Ничья, если метрика отличается не больше чем на эту долю.
# Пороги заданы до прогона и не подстраиваются под результаты.
RAM_TIE_RATIO = 0.10
SPEED_TIE_RATIO = 0.10
TTFT_TIE_RATIO = 0.10

# Потолок рабочего набора процессов ollama/llama или size из /api/ps.
# Машина автора: около 15,5 ГиБ RAM, дискретной видеокарты нет.
# 10 ГиБ оставляют место системе и уже загруженным эмбеддингам.
RAM_CAP_BYTES = 10 * 1024 ** 3

QUESTIONS = 10

# Окно базовых вариантов. Промпты полного контекста дня 28
# (runs.json, control_full, prompt_eval_count) лежат в диапазоне 1734-2279
# при num_ctx 32768. Ответ дня 28 ограничен num_predict=768.
# 1734+768 и 2279+768 помещаются в 4096 и не помещаются в 2048 целиком.
BASE_NUM_CTX = 4096

# Время до первого токена и скорость. Описание способа, не результат замера.
TTFT_METHOD = (
    "Время до первого токена снимается так: POST /api/chat со stream=true, "
    "секундомер от отправки запроса до первого куска, где message.content "
    "содержит непробельный текст. В таблицу входит медиана по 10 вопросам. "
    "Перед вариантом модель выгружается, поэтому первый вопрос включает загрузку весов. "
    "В записи варианта отдельно лежат холодное время первого вопроса и медиана остальных. "
    "Скорость: сумма eval_count разделить на сумму eval_duration по всем попыткам, "
    "включая повторы формата. Единица Ollama для длительности - наносекунды."
)

RAM_METHOD = (
    "Память измеряется как в дне 26. Пока идёт ответ, сэмплер читает суммарный "
    "рабочий набор процессов ollama, Ollama App и llama-server: на Windows это Working Set, "
    "на Linux VmRSS. Пик варианта - максимум по вопросам. "
    "Рядом пишется наибольший size из GET /api/ps для этой модели, пока она держится "
    "в памяти (keep_alive 30 минут на время одного варианта, как в дне 28)."
)

EXPECTED_HOST = {
    "os": "Windows 11",
    "cpu": "Intel Core Ultra 5 125H",
    "cpu_cores": 18,
    "ram_gib": 15.5,
    "gpu": "Intel Graphics",
    "discrete_gpu": False,
    "ollama": "0.40.21",
}


def _variant(
    vid: str,
    title: str,
    group: str,
    model: str,
    quant: str,
    num_ctx: int,
    template: str,
    *,
    default: bool = True,
    pull: bool = False,
    library_size: str = "",
    library_digest: str = "",
    note: str = "",
) -> dict:
    return {
        "id": vid,
        "title": title,
        "group": group,
        "model": model,
        "quant": quant,
        "num_ctx": num_ctx,
        "template": template,
        "default": default,
        "pull": pull,
        "library_size": library_size,
        "library_digest": library_digest,
        "note": note,
    }


# Порядок фиксирует последнюю ступень правила выбора: при полной ничьей
# берётся более ранний вариант.
VARIANTS: list[dict] = [
    _variant(
        "quant-3b-q4",
        "3b Q4_K_M, окно 4096, базовый шаблон",
        "quant",
        "qwen2.5:3b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "base",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note=(
            "Короткий тег qwen2.5:3b уже стоит и совпадает с "
            "qwen2.5:3b-instruct-q4_K_M. Это база для квантования, "
            "для сравнения с 7b и 0.5b, для окна 4096 и для базового шаблона. "
            "Отдельным прогоном её не дублируем."
        ),
    ),
    _variant(
        "quant-3b-q8",
        "3b Q8_0, окно 4096, базовый шаблон",
        "quant",
        "qwen2.5:3b-instruct-q8_0",
        "Q8_0",
        BASE_NUM_CTX,
        "base",
        pull=True,
        library_size="3,3 ГБ",
        library_digest="cd6aa8b25d7a",
        note="Тот же размер 3b, более точное квантование. Тег нужно скачать.",
    ),
    _variant(
        "size-0.5b-q4",
        "0.5b Q4_K_M, окно 4096, базовый шаблон",
        "size",
        "qwen2.5:0.5b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "base",
        library_size="398 МБ",
        library_digest="a8b0c5157701",
        note="Короткий тег совпадает с qwen2.5:0.5b-instruct-q4_K_M. Уже стоит.",
    ),
    _variant(
        "size-7b-q4",
        "7b Q4_K_M, окно 4096, базовый шаблон",
        "size",
        "qwen2.5:7b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "base",
        library_size="4,7 ГБ",
        library_digest="845dbda0ea48",
        note="Короткий тег совпадает с qwen2.5:7b-instruct-q4_K_M. Уже стоит.",
    ),
    _variant(
        "size-7b-q3",
        "7b Q3_K_M, окно 4096, базовый шаблон",
        "size",
        "qwen2.5:7b-instruct-q3_K_M",
        "Q3_K_M",
        BASE_NUM_CTX,
        "base",
        pull=True,
        library_size="3,8 ГБ",
        library_digest="29492a928341",
        note=(
            "Большая модель в более грубом кванте. Тег qwen2.5:7b-instruct-q2_K "
            "в библиотеке тоже есть (digest 94ac6d14b93f, 3,0 ГБ), в матрицу он не входит: "
            "q3_K_M грубее Q4 и мягче, чем q2_K."
        ),
    ),
    _variant(
        "ctx-2048",
        "3b Q4_K_M, окно 2048, базовый шаблон",
        "context",
        "qwen2.5:3b",
        "Q4_K_M",
        2048,
        "base",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note=(
            "2048 ниже длинных промптов дня 28 (до 2279 токенов) и не оставляет "
            "место под num_predict 768. Часть промптов должна упереться в окно."
        ),
    ),
    _variant(
        "ctx-8192",
        "3b Q4_K_M, окно 8192, базовый шаблон",
        "context",
        "qwen2.5:3b",
        "Q4_K_M",
        8192,
        "base",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note="Запас над 2279+768. Сравнивается с базовым окном 4096, а не с 32768.",
    ),
    _variant(
        "prompt-short",
        "3b Q4_K_M, окно 4096, короткий шаблон",
        "prompt",
        "qwen2.5:3b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "short",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note="Короткая инструкция. Схема JSON по-прежнему уходит в format Ollama.",
    ),
    _variant(
        "prompt-fewshot",
        "3b Q4_K_M, окно 4096, шаблон с примером",
        "prompt",
        "qwen2.5:3b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "fewshot",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note=(
            "К базовому тексту дня 28 добавлен один пример JSON с дословной цитатой. "
            "Пример выдуман (код DEMO-FORMAT-17) и к корпусу не относится."
        ),
    ),
    _variant(
        "prompt-norefuse",
        "3b Q4_K_M, окно 4096, шаблон без лишнего отказа",
        "prompt",
        "qwen2.5:3b",
        "Q4_K_M",
        BASE_NUM_CTX,
        "norefuse",
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note=(
            "К базовому тексту добавлен запрет отвечать «Не знаю», если факт уже есть "
            "во фрагменте. В дне 28 на контрольных локальная модель отказалась 8 раз из 10, "
            "хотя поиск находил нужные чанки."
        ),
    ),
    _variant(
        "ctx-32768",
        "3b Q4_K_M, окно 32768, базовый шаблон",
        "context",
        "qwen2.5:3b",
        "Q4_K_M",
        32768,
        "base",
        default=False,
        library_size="1,9 ГБ",
        library_digest="357c53fb659c",
        note=(
            "В полный прогон не входит. День 28 уже ходил в модель с num_ctx 32768 "
            "из карточки модели, а промпт был около 2 тысяч токенов. "
            "Окно 32768 здесь только раздувает KV-кэш. Запускается явно: "
            "--variant ctx-32768."
        ),
    ),
]


def default_variants() -> list[dict]:
    return [item for item in VARIANTS if item["default"]]


def variant_by_id(vid: str) -> dict | None:
    for item in VARIANTS:
        if item["id"] == vid:
            return item
    return None


def pulls() -> list[dict]:
    return [item for item in VARIANTS if item["pull"]]
