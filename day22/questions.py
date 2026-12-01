"""Десять контрольных вопросов по корпусу дня 21.

Ожидания и источники сверены с текстами в day21/corpus, факты не выдуманы.
Критерий верности ответа и «нужный чанк в выдаче» описан в eval.py и report.md.
"""

from __future__ import annotations

from typing import Any


# k по умолчанию — сколько чанков уходит в RAG-контекст.
DEFAULT_K = 5
DEFAULT_STRATEGY = "structural"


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
        "q02-outage",
        "Какую несуществующую команду подставляют серверу files, чтобы проверить отказ в дне 20?",
        "Серверу files подставляют команду __missing_mcp_server_day20__.",
        "articles/day20-orchestration.md",
        must=["__missing_mcp_server_day20__"],
        evidence=["__missing_mcp_server_day20__"],
        expected_section="Жизненный цикл соединений",
    ),
    _q(
        "q03-fail",
        "Цепочка дня 19: ошибка на втором шаге, документ broken, save_to_file не вызывался. Какой токен был в документе broken?",
        "В документе был маркер <<<FAIL_SUMMARIZE>>>.",
        "articles/day19-pipeline.md",
        must=["FAIL_SUMMARIZE"],
        evidence=["FAIL_SUMMARIZE"],
        expected_section="Ошибка на втором шаге",
    ),
    _q(
        "q04-notes",
        "Как называется MCP-сервер дня 19 в живом прогоне и какие id заметок нашёл успешный поиск про MCP и память агента?",
        "Сервер notes-pipeline, четыре id: mcp, memory, scheduler, pipeline.",
        "articles/day19-pipeline.md",
        must=["notes-pipeline", "memory", "scheduler", "pipeline"],
        words=["mcp"],
        evidence=["notes-pipeline", "`mcp`", "`memory`"],
        expected_section="Результаты",
    ),
    _q(
        "q05-task",
        "В каком файле хранится состояние задачи дня 13 и какой строкой модель предлагает переход на новый этап?",
        "Состояние лежит в task.json, модель предлагает переход строкой ПЕРЕХОД: <этап>.",
        "articles/day13-states.md",
        must=["task.json", "ПЕРЕХОД"],
        evidence=["task.json"],
        expected_section="День 13. Состояние задачи",
    ),
    _q(
        "q06-tokens",
        "Сколько токенов потратил способ «Свой промпт» при максимальном рассуждении в дне 3 и сколько верных ответов из 8 он дал?",
        "17149 токенов и 7 верных из 8.",
        "articles/day03-reasoning.md",
        must=["17149"],
        any_of=[["7 из 8", "7/8", "7 из8", "верных: 7", "7 верных"]],
        evidence=["17149"],
        expected_section="Вывод",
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
        "q08-schema",
        "Что произошло со строгой JSON Schema в дне 2 и какие режимы response_format принимает DeepSeek?",
        "Строгая JSON Schema дала HTTP 400: DeepSeek её не принимает. Допустимы text и json_object.",
        "pdf/day02-format.pdf",
        must=["400", "json_object"],
        any_of=[["text", "`text`"]],
        evidence=["json_object"],
        expected_section="Страница 1",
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
                "ошибок всего 1",
                "ошибок 1",
            ]
        ],
        evidence=["97.5"],
        expected_section="Страница 2",
    ),
    _q(
        "q10-guard",
        "Что делает класс PipelineGuard в pipeline.py, если search вернул пустой результат? Вызывается ли после этого summarize?",
        "PipelineGuard останавливает цепочку на search и не даёт вызвать summarize.",
        "code/pipeline.py",
        must=["summarize"],
        any_of=[
            [
                "не вызыва",
                "не будет вызван",
                "не вызывается",
                "блокир",
                "запрещ",
                "останов",
                "не допуска",
            ]
        ],
        evidence=["PipelineGuard"],
        expected_section="PipelineGuard",
    ),
]


def get_questions() -> list[dict[str, Any]]:
    return [dict(item) for item in QUESTIONS]


def question_by_id(qid: str) -> dict[str, Any]:
    for item in QUESTIONS:
        if item["id"] == qid:
            return dict(item)
    raise KeyError(qid)
