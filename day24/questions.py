"""Десять контрольных вопросов и пять ловушек по корпусу дня 21.

Контрольные опираются на те же факты, что в днях 22–23, но живут в этом файле.
Ожидания сверены с текстами в day21/corpus, факты не выдуманы.

Ловушки близки по теме (оркестрация MCP, пайплайн, планировщик, модели,
форматы), но ответа в корпусе нет: это не посторонние вопросы вроде спорта.
"""

from __future__ import annotations

from typing import Any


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
    kind: str = "control",
) -> dict[str, Any]:
    return {
        "id": qid,
        "kind": kind,
        "question": question,
        "expected": expected,
        "source_doc": source_doc,
        "expected_section": expected_section,
        "must": list(must),
        "any_of": [list(group) for group in (any_of or [])],
        "words": list(words or []),
        "evidence": list(evidence),
    }


CONTROL_QUESTIONS: list[dict[str, Any]] = [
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
    ),
    _q(
        "q04-is-search-empty",
        "Какая функция в pipeline.py считает результат поиска пустым, если в payload поле empty истинно, список hits пуст или count равен нулю?",
        "Функция is_search_empty.",
        "code/pipeline.py",
        must=["is_search_empty"],
        evidence=["is_search_empty"],
        expected_section="is_search_empty",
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


TRAP_QUESTIONS: list[dict[str, Any]] = [
    _q(
        "t01-files-port",
        "Какой TCP-порт слушает MCP-сервер files в оркестрации дня 20, когда агент читает бриф из песочницы?",
        "В корпусе TCP-порт сервера files не указан.",
        "",
        must=[],
        evidence=[],
        kind="trap",
    ),
    _q(
        "t02-mcp-version",
        "Какая версия спецификации протокола MCP указана в пайплайне дня 19 у сервера notes-pipeline?",
        "В корпусе версия спецификации протокола MCP не указана.",
        "",
        must=[],
        evidence=[],
        kind="trap",
    ),
    _q(
        "t03-workers",
        "Сколько параллельных воркеров по умолчанию поднимает планировщик в scheduler.py, если не передать флаг --workers?",
        "В корпусе флага --workers и числа воркеров нет.",
        "",
        must=[],
        evidence=[],
        kind="trap",
    ),
    _q(
        "t04-summary-limit",
        "Какой максимальный размер сводки в символах задан у инструмента summarize сервера notes-pipeline?",
        "В корпусе лимит размера сводки summarize не задан.",
        "",
        must=[],
        evidence=[],
        kind="trap",
    ),
    _q(
        "t05-retry-ms",
        "Через сколько миллисекунд оркестратор дня 20 автоматически повторяет вызов, если сервер notes не поднялся?",
        "В корпусе интервал автоматического повтора вызова не указан.",
        "",
        must=[],
        evidence=[],
        kind="trap",
    ),
]


def get_control_questions() -> list[dict[str, Any]]:
    return [dict(item) for item in CONTROL_QUESTIONS]


def get_trap_questions() -> list[dict[str, Any]]:
    return [dict(item) for item in TRAP_QUESTIONS]


def get_questions() -> list[dict[str, Any]]:
    return get_control_questions() + get_trap_questions()


def question_by_id(qid: str) -> dict[str, Any]:
    for item in get_questions():
        if item["id"] == qid:
            return dict(item)
    raise KeyError(qid)
