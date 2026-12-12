"""Подходы и база дня 29. Числа качества подходов здесь не задаются.

База ниже - живой прогон дня 29 на Windows-ПК автора (CPU, без видеокарты).
В day29/runs.json этих чисел нет, и этот эксперимент тот файл не переписывает.
Где автор не назвал отказы отдельно, поле refusals пустое.
Ловушки и время дня 29 автор не приводил.
"""

from __future__ import annotations

from typing import Any

# Лучший прогон дня 29. На нём и сравниваем способы по умолчанию.
DEFAULT_MODEL = "qwen2.5:7b-instruct-q3_K_M"
NUM_CTX = 4096
TOP_K = 3

# Короткие ответы. JSON дня 28 по-прежнему идёт с num_predict дня 28 (768):
# обрезка схемы только добавила бы пересдачи формата.
PLAIN_PREDICT = 256
QUOTE_PREDICT = 320
ANSWER_PREDICT = 256

NO_QUOTE = "НЕТ_ЦИТАТЫ"
CONTROLS = 10
TRAPS = 5

# Прикидка длительности, не замер. 3 ток/с - цифра автора про 7b на CPU.
GEN_TOKENS_PER_SEC = 3
CALL_MINUTES = (2, 4)

# Машина, на которую рассчитан живой прогон. Совпадает с днём 29.
EXPECTED_HOST = {
    "os": "Windows 11",
    "cpu": "Intel Core Ultra 5 125H",
    "cpu_cores": 18,
    "ram_gib": 15.5,
    "gpu": "Intel Graphics",
    "discrete_gpu": False,
    "ollama": "0.40.21",
}


def _approach(aid: str, title: str, summary: str) -> dict[str, Any]:
    return {"id": aid, "title": title, "summary": summary}


# Порядок - последняя ступень правила: при полной ничьей берётся более ранний.
APPROACHES: list[dict[str, Any]] = [
    _approach(
        "retry-refuse",
        "Повтор после отказа",
        "Схема JSON дня 28 и все чанки выдачи. Если модель отказалась, "
        "хотя чанки есть и контекст не слабый, один дополнительный вызов. "
        "В день 28 такой отказ уже проходит проверку, и второго захода нет.",
    ),
    _approach(
        "plain",
        "Обычный текст без JSON-схемы",
        "Те же чанки, без поля format со схемой. Ответ обычным текстом "
        "кладётся в answer, и его считает оценка дня 28. "
        "Ожидаемые факты в промпт не подставляются.",
    ),
    _approach(
        "top3",
        "Только 3 первых чанка",
        "Поиск тот же. В промпт идут 3 первых чанка выдачи и схема JSON дня 28. "
        "Полный список чанков пишется в результат, чтобы было видно, что отрезали.",
    ),
    _approach(
        "quote-then-answer",
        "Сначала дословная цитата, потом ответ",
        "Первый вызов только копирует кусок текста. Кусок принимается, "
        "если он дословно есть в чанке. Второй вызов отвечает обычным текстом "
        "по этой цитате. Если цитаты нет, в оценку уходит отказ, а пересказ ответом не становится.",
    ),
]


def _baseline(
    bid: str,
    model: str,
    correct: int,
    refusals: int | None,
    *,
    anchor: bool = False,
    best: bool = False,
    note: str = "",
) -> dict[str, Any]:
    return {
        "id": bid,
        "model": model,
        "correct": correct,
        "total": CONTROLS,
        "refusals": refusals,
        "anchor": anchor,
        "best": best,
        "note": note,
    }


# Якорь (anchor) - прогон того же тега, с которым сравнивается --model.
# У qwen2.5:3b несколько строк дня 29 (окно и шаблон). Якорь - базовый quant-3b-q4.
DAY29_BASELINES: list[dict[str, Any]] = [
    _baseline(
        "quant-3b-q4",
        "qwen2.5:3b",
        1,
        8,
        anchor=True,
        note="окно 4096, шаблон дня 28",
    ),
    _baseline(
        "quant-3b-q8",
        "qwen2.5:3b-instruct-q8_0",
        2,
        5,
        anchor=True,
        note="тот же размер 3b, квант Q8_0",
    ),
    _baseline(
        "size-0.5b-q4",
        "qwen2.5:0.5b",
        0,
        None,
        anchor=True,
        note="число отказов автор отдельно не назвал",
    ),
    _baseline(
        "size-7b-q4",
        "qwen2.5:7b",
        0,
        10,
        anchor=True,
        note="все 10 ответов - отказы",
    ),
    _baseline(
        "size-7b-q3",
        DEFAULT_MODEL,
        3,
        7,
        anchor=True,
        best=True,
        note="лучший прогон дня 29",
    ),
    _baseline("ctx-2048", "qwen2.5:3b", 0, None, note="окно 2048, шаблон дня 28"),
    _baseline("ctx-8192", "qwen2.5:3b", 1, None, note="окно 8192, шаблон дня 28"),
    _baseline("prompt-short", "qwen2.5:3b", 0, None, note="короткий шаблон"),
    _baseline("prompt-fewshot", "qwen2.5:3b", 0, None, note="шаблон с примером"),
    _baseline(
        "prompt-norefuse",
        "qwen2.5:3b",
        1,
        None,
        note="запрет отказа в тексте промпта, верных всё равно 1 из 10",
    ),
]


def approach_by_id(aid: str) -> dict[str, Any] | None:
    for item in APPROACHES:
        if item["id"] == aid:
            return item
    return None


def default_approach_ids() -> list[str]:
    return [item["id"] for item in APPROACHES]


def best_baseline() -> dict[str, Any]:
    for item in DAY29_BASELINES:
        if item["best"]:
            return item
    raise RuntimeError("В базе дня 29 нет лучшего прогона")


def anchor_for_model(model: str) -> dict[str, Any]:
    """Якорь того же тега. Если тега в дне 29 не было, сравнение с лучшим прогоном."""
    for item in DAY29_BASELINES:
        if item["anchor"] and item["model"] == model:
            return item
    return best_baseline()
