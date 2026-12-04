"""Два длинных сценария мини-чата по корпусу дня 21.

«Сообщение» — реплика пользователя (ход). В каждом сценарии 13 ходов
пользователя, из них ровно 5 неполных follow-up, где предмет назван
только в предыдущих репликах. Ожидания сверены с текстами корпуса,
факты не выдуманы.
"""

from __future__ import annotations

from typing import Any


def _turn(
    turn_id: str,
    text: str,
    *,
    followup: bool = False,
    expected_question: str = "",
    source_doc: str = "",
    evidence: list[str] | None = None,
    recall_goal: bool = False,
) -> dict[str, Any]:
    return {
        "id": turn_id,
        "text": text,
        "followup": followup,
        "expected_question": expected_question,
        "source_doc": source_doc,
        "evidence": list(evidence or []),
        "recall_goal": recall_goal,
    }


SCENARIO_PIPELINE: dict[str, Any] = {
    "id": "s1-pipeline",
    "title": "Пайплайн MCP-инструментов дня 19",
    "goal": (
        "разобраться, как устроен пайплайн MCP-инструментов дня 19 — "
        "порядок шагов, обработка пустого поиска и успешная цепочка"
    ),
    "constraints": [
        "опирайся только на корпус дня 21 и ничего не выдумывай",
    ],
    "about": (
        "Диалог про оркестратор дня 19: порядок search → summarize → save_to_file, "
        "маркеры пустого поиска и сломанного источника, сервер notes-pipeline "
        "и функция is_search_empty в pipeline.py."
    ),
    "turns": [
        _turn(
            "s1-t01-goal",
            "Моя цель: разобраться, как устроен пайплайн MCP-инструментов дня 19 — "
            "порядок шагов, обработка пустого поиска и успешная цепочка. "
            "Ограничение: опирайся только на корпус дня 21 и ничего не выдумывай. "
            "С чего состоит этот пайплайн?",
        ),
        _turn(
            "s1-t02-tools",
            "Какие три инструмента входят в цепочку и в каком порядке они вызываются?",
        ),
        _turn(
            "s1-t03-first-tool",
            "А что делает первый из них?",
            followup=True,
            expected_question=(
                "Что делает первый инструмент пайплайна дня 19 — search?"
            ),
            source_doc="articles/day19-pipeline.md",
            evidence=["search", "Ищет в локальном корпусе"],
        ),
        _turn(
            "s1-t04-empty-markers",
            "Какими маркерами в запросе включают сценарий пустого поиска?",
        ),
        _turn(
            "s1-t05-empty-stop",
            "А что тогда происходит с остальными шагами цепочки?",
            followup=True,
            expected_question=(
                "Что происходит с summarize и save_to_file, если в запросе "
                "маркер пустого поиска или __empty__?"
            ),
            source_doc="articles/day19-pipeline.md",
            evidence=["Пустой поиск останавливает цепочку на `search`"],
        ),
        _turn(
            "s1-t06-server",
            "Как называется MCP-сервер дня 19 в живом прогоне?",
        ),
        _turn(
            "s1-t07-note-ids",
            "А какие id заметок он нашёл в успешном поиске?",
            followup=True,
            expected_question=(
                "Какие id заметок нашёл MCP-сервер notes-pipeline в успешном поиске?"
            ),
            source_doc="articles/day19-pipeline.md",
            evidence=["`mcp`", "`memory`", "`scheduler`", "`pipeline`"],
        ),
        _turn(
            "s1-t08-function",
            "Какая функция в pipeline.py считает результат поиска пустым?",
        ),
        _turn(
            "s1-t09-conditions",
            "А по каким условиям она это делает?",
            followup=True,
            expected_question=(
                "По каким условиям функция is_search_empty считает результат поиска пустым?"
            ),
            source_doc="code/pipeline.py",
            evidence=["is_search_empty", 'payload.get("empty") is True'],
        ),
        _turn(
            "s1-t10-fail-marker",
            "Какой маркер в запросе включает сломанный источник, на котором падает summarize?",
        ),
        _turn(
            "s1-t11-save-skipped",
            "А вызывается ли после этой ошибки сохранение файла?",
            followup=True,
            expected_question=(
                "Вызывается ли save_to_file после ошибки summarize на сломанном источнике "
                "с маркером __fail__ или <<<FAIL_SUMMARIZE>>>?"
            ),
            source_doc="articles/day19-pipeline.md",
            evidence=["`save_to_file`", "не вызывался"],
        ),
        _turn(
            "s1-t12-success-file",
            "Какой файл должен был получиться в успешном сценарии пайплайна?",
        ),
        _turn(
            "s1-t13-goal-recall",
            "Напомни цель этого диалога и коротко перечисли, что уже уточнено по пайплайну дня 19.",
            recall_goal=True,
        ),
    ],
}


SCENARIO_SCHEDULER: dict[str, Any] = {
    "id": "s2-scheduler",
    "title": "Планировщик MCP-заданий дня 18",
    "goal": (
        "выяснить, как устроен планировщик MCP-заданий дня 18 — какие инструменты "
        "он вызывает, как считает сводку, и что будет, если запустить фоновый цикл повторно"
    ),
    "constraints": [
        "только факты из корпуса, без догадок",
    ],
    "about": (
        "Диалог про планировщик дня 18 и код scheduler.py: инструменты collect_metrics, "
        "save_sample и read_period, сводка по всем запускам, повторный start_background "
        "и то, что файл базы не попадает в git."
    ),
    "turns": [
        _turn(
            "s2-t01-goal",
            "Моя цель: выяснить, как устроен планировщик MCP-заданий дня 18 — какие "
            "инструменты он вызывает, как считает сводку, и что будет, если запустить "
            "фоновый цикл повторно. Ограничение: только факты из корпуса, без догадок. "
            "Опиши планировщик в целом?",
        ),
        _turn(
            "s2-t02-tools",
            "Какие три MCP-инструмента использует планировщик и что делает каждый?",
        ),
        _turn(
            "s2-t03-cycle",
            "А что он вызывает в цикле раз в interval секунд?",
            followup=True,
            expected_question=(
                "Что планировщик дня 18 вызывает в цикле раз в interval секунд?"
            ),
            source_doc="pdf/day18-scheduler.pdf",
            evidence=["collect_metrics", "save_sample"],
        ),
        _turn(
            "s2-t04-summary",
            "Как считается сводка за период — по всем запускам или только по последнему?",
        ),
        _turn(
            "s2-t05-ticks",
            "А какие числа событий были у четырёх тиков?",
            followup=True,
            expected_question=(
                "Какие числа событий были у четырёх тиков сводки планировщика дня 18?"
            ),
            source_doc="pdf/day18-scheduler.pdf",
            evidence=["3, 5, 7, 9", "сумма 24"],
        ),
        _turn(
            "s2-t06-already-running",
            "Что произойдёт в scheduler.py, если вызвать start_background, когда фоновый поток уже работает?",
        ),
        _turn(
            "s2-t07-exception",
            "А какой тип исключения при этом бросается?",
            followup=True,
            expected_question=(
                "Какой тип исключения бросает start_background в scheduler.py, "
                "если планировщик уже запущен?"
            ),
            source_doc="code/scheduler.py",
            evidence=["RuntimeError", "планировщик уже запущен"],
        ),
        _turn(
            "s2-t08-flags",
            "Какими флагами или переменными задаются интервал, число сборов и путь к базе?",
        ),
        _turn(
            "s2-t09-defaults",
            "А какие значения у них по умолчанию для демо и прогона?",
            followup=True,
            expected_question=(
                "Какие значения по умолчанию у --interval, --runs и демо-прогона планировщика дня 18?"
            ),
            source_doc="pdf/day18-scheduler.pdf",
            evidence=["4 сбора каждую секунду"],
        ),
        _turn(
            "s2-t10-metrics-db",
            "Через какую переменную задаётся путь к SQLite-хранилищу метрик?",
        ),
        _turn(
            "s2-t11-git",
            "А попадает ли этот файл базы в git?",
            followup=True,
            expected_question=(
                "Попадает ли файл базы METRICS_DB планировщика дня 18 в git?"
            ),
            source_doc="pdf/day18-scheduler.pdf",
            evidence=["Файл базы в git не попадает"],
        ),
        _turn(
            "s2-t12-rss",
            "Какой живой показатель процесса снимается рядом с очередью событий, но не обязателен для агрегации?",
        ),
        _turn(
            "s2-t13-goal-recall",
            "Напомни цель этого диалога и что уже выяснили про повторный запуск планировщика.",
            recall_goal=True,
        ),
    ],
}


SCENARIOS: tuple[dict[str, Any], ...] = (SCENARIO_PIPELINE, SCENARIO_SCHEDULER)


def get_scenarios() -> list[dict[str, Any]]:
    return [dict(item) for item in SCENARIOS]


def followup_turns(scenario: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(item) for item in scenario.get("turns") or [] if item.get("followup")]


def validate_scenario(scenario: dict[str, Any]) -> None:
    turns = list(scenario.get("turns") or [])
    if not 10 <= len(turns) <= 15:
        raise ValueError(
            f"{scenario.get('id')}: ожидалось 10–15 ходов пользователя, получено {len(turns)}"
        )
    followups = followup_turns(scenario)
    if len(followups) != 5:
        raise ValueError(
            f"{scenario.get('id')}: ожидалось ровно 5 неполных вопросов, получено {len(followups)}"
        )
    for item in followups:
        if not item.get("evidence") or not item.get("source_doc"):
            raise ValueError(f"{item.get('id')}: у неполного вопроса нет source_doc или evidence")
        if not item.get("expected_question"):
            raise ValueError(f"{item.get('id')}: нет ожидаемого полного смысла")
