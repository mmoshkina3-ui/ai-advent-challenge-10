"""Десять контрольных вопросов по корпусу дня 21.

В набор входят формулировки, где векторный поиск может промахнуться:
точное имя функции, код ошибки, номер версии и редкий идентификатор.
Ожидания сверены с текстами в day21/corpus, факты не выдуманы.
"""

from __future__ import annotations

from typing import Any

from settings import DEFAULT_INDEX, TOP_K_AFTER


DEFAULT_K = TOP_K_AFTER
DEFAULT_STRATEGY = DEFAULT_INDEX


def _q(
    qid: str,
    question: str,
    expected: str,
    source_doc: str,
    must: list[str],
    evidence: list[str],
    any_of: list[list[str]] | None = None,
    words: list[str] | None = None,
    expected_section: str = "",
    lexical_target: str = "",
) -> dict[str, Any]:
    return {
        "id": qid,
        "question": question,
        "expected": expected,
        "source_doc": source_doc,
        "expected_section": expected_section,
        "must": list(must),
        "any_of": [list(group) for group in (any_of or [])],
        "words": list(words or []),
        "evidence": list(evidence),
        "lexical_target": lexical_target,
    }


QUESTIONS: list[dict[str, Any]] = [
    _q(
        "q01-brief",
        "Какой код содержался в брифе brief.txt, который агент дня 20 прочитал инструментом read_text_file с сервера files в длинном флоу?",
        "В брифе был код ORCH-20-BRIEF.",
        "articles/day20-orchestration.md",
        must=["ORCH-20-BRIEF"],
        evidence=["ORCH-20-BRIEF"],
        expected_section="Живые прогоны",
    ),
    _q(
        "q02-empty-marker",
        "Какими маркерами в запросе дня 19 включают сценарий пустого поиска, чтобы search всегда возвращал пустой результат?",
        "Маркеры «пустой поиск» или __empty__.",
        "articles/day19-pipeline.md",
        must=["__empty__"],
        any_of=[["пустой поиск"]],
        evidence=["__empty__"],
        expected_section="День 19. Композиция MCP-инструментов",
        lexical_target="__empty__",
    ),
    _q(
        "q03-notes",
        "Как называется MCP-сервер дня 19 в живом прогоне и какие id заметок нашёл успешный поиск про MCP и память агента?",
        "Сервер notes-pipeline, четыре id: mcp, memory, scheduler, pipeline.",
        "articles/day19-pipeline.md",
        must=["notes-pipeline", "memory", "scheduler", "pipeline"],
        words=["mcp"],
        evidence=["notes-pipeline", "`mcp`", "`memory`"],
        expected_section="Результаты",
        lexical_target="notes-pipeline",
    ),
    _q(
        "q04-is-search-empty",
        "Какая функция в pipeline.py считает результат поиска пустым, если в payload поле empty истинно, список hits пуст или count равен нулю?",
        "Функция is_search_empty.",
        "code/pipeline.py",
        must=["is_search_empty"],
        evidence=["is_search_empty"],
        expected_section="is_search_empty",
        lexical_target="is_search_empty",
    ),
    _q(
        "q05-already-running",
        "Что произойдёт в scheduler.py, если вызвать start_background, когда фоновый поток планировщика уже работает?",
        "Метод бросает RuntimeError с текстом «планировщик уже запущен».",
        "code/scheduler.py",
        must=["планировщик уже запущен"],
        any_of=[["RuntimeError", "исключение", "ошибк"]],
        evidence=["планировщик уже запущен"],
        expected_section="start_background",
        lexical_target="планировщик уже запущен",
    ),
    _q(
        "q06-schema",
        "Что произошло со строгой JSON Schema в дне 2 и какие режимы response_format принимает DeepSeek?",
        "Строгая JSON Schema дала HTTP 400: DeepSeek её не принимает. Допустимы text и json_object.",
        "pdf/day02-format.pdf",
        must=["400", "json_object"],
        any_of=[["text", "`text`"]],
        evidence=["json_object"],
        expected_section="Страница 1",
        lexical_target="HTTP 400",
    ),
    _q(
        "q07-gemma",
        "Какая бесплатная модель участвовала в сравнении дня 5 и сколько задач из 8 она решила?",
        "google/gemma-4-31b-it:free, 3 из 8.",
        "articles/day05-models.md",
        must=["gemma-4-31b-it:free"],
        any_of=[["3 из 8", "3/8", "3 верных", "верных: 3"]],
        evidence=["gemma-4-31b-it:free"],
        expected_section="День 5. Версии моделей",
        lexical_target="gemma-4-31b-it:free",
    ),
    _q(
        "q08-tokens",
        "Сколько токенов потратил способ «Свой промпт» при максимальном рассуждении в дне 3 и сколько верных ответов из 8 он дал?",
        "17149 токенов и 7 верных из 8.",
        "articles/day03-reasoning.md",
        must=["17149"],
        any_of=[["7 из 8", "7/8", "7 из8", "верных: 7", "7 верных"]],
        evidence=["17149"],
        expected_section="Вывод",
    ),
    _q(
        "q09-latency",
        "Какие значения latency min/avg/max и сколько ошибок в сводке за период планировщика дня 18 после четырёх сборов 27 ноября 2026?",
        "latency min/avg/max 75 / 97.5 / 120, ошибок всего 1 (тик 3).",
        "pdf/day18-scheduler.pdf",
        must=["75", "97.5", "120"],
        any_of=[
            [
                "тик 3",
                "tick 3",
                "ошибок всего 1",
                "1 ошибка",
                "одна ошибка",
                "ошибок: 1",
                "ошибок — 1",
                "ошибок 1",
            ]
        ],
        evidence=["97.5"],
        expected_section="Страница 2",
    ),
    _q(
        "q10-task",
        "В каком файле хранится состояние задачи дня 13 и какой строкой модель предлагает переход на новый этап?",
        "Состояние лежит в task.json, модель предлагает переход строкой ПЕРЕХОД: <этап>.",
        "articles/day13-states.md",
        must=["task.json", "ПЕРЕХОД"],
        evidence=["task.json"],
        expected_section="День 13. Состояние задачи",
    ),
]


def get_questions() -> list[dict[str, Any]]:
    return [dict(item) for item in QUESTIONS]


def question_by_id(qid: str) -> dict[str, Any]:
    for item in QUESTIONS:
        if item["id"] == qid:
            return dict(item)
    raise KeyError(qid)
