"""Отчёт только из runs.json, каталога способов и заявленной базы дня 29.

Числа способов, которых нет в runs.json, сюда не подставляются.
"""

from __future__ import annotations

from typing import Any

import paths
from settings import (
    APPROACHES,
    CALL_MINUTES,
    CONTROLS,
    DAY29_BASELINES,
    DEFAULT_MODEL,
    GEN_TOKENS_PER_SEC,
    NUM_CTX,
    TOP_K,
    TRAPS,
    anchor_for_model,
    best_baseline,
    default_approach_ids,
)

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"
DAY29_RUNS = paths.DAY29 / "runs.json"

_BASELINE_NOTE = (
    "Числа базы переписаны из живого прогона дня 29 на Windows-ПК автора (CPU, без видеокарты). "
    "Файл day29/runs.json этот эксперимент не меняет: там по-прежнему заглушка без замеров. "
    "Время и отказы на ловушках автор для дня 29 не приводил. "
    "Где число отказов не названо отдельно, в таблице стоит «не названо»."
)


def pending_runs() -> dict[str, Any]:
    return {
        "day": "29-improve",
        "live_run": False,
        "complete": False,
        "note": (
            "Живого прогона улучшения не было. На машине сборки нет моделей Ollama, "
            "числа верных ответов, отказов, ловушек и времени не подставлены."
        ),
        "model_default": DEFAULT_MODEL,
        "num_ctx": NUM_CTX,
        "expected_host": {
            "os": "Windows 11",
            "cpu": "Intel Core Ultra 5 125H",
            "cpu_cores": 18,
            "ram_gib": 15.5,
            "gpu": "Intel Graphics",
            "discrete_gpu": False,
            "ollama": "0.40.21",
        },
        "approaches": {},
        "retrieval": None,
    }


def commands() -> list[str]:
    """Команды из каталога day29\\improve. cmd и PowerShell принимают те же строки."""
    return [
        "python -m unittest test_improve.py",
        "python -m pip install -r ..\\..\\day21\\requirements.txt",
        "python check_improve.py --list",
        "python check_improve.py --approach retry-refuse",
        "python check_improve.py --approach plain",
        "python check_improve.py --approach top3",
        "python check_improve.py --approach quote-then-answer",
        "python check_improve.py",
        "python check_improve.py --report-only",
        "python check_improve.py --model qwen2.5:3b --approach plain",
        "python check_improve.py --model qwen2.5:14b --approach plain",
    ]


def records_of(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    raw = (payload or {}).get("approaches") or {}
    if isinstance(raw, dict):
        return [item for item in raw.values() if isinstance(item, dict)]
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    return []


def _summary(record: dict[str, Any], kind: str) -> dict[str, Any]:
    block = record.get(kind) if isinstance(record.get(kind), dict) else {}
    summary = block.get("summary") if isinstance(block, dict) else {}
    return summary if isinstance(summary, dict) else {}


def _snapshot(record: dict[str, Any]) -> dict[str, Any]:
    controls = _summary(record, "controls")
    traps = _summary(record, "traps")
    return {
        "approach": record.get("approach"),
        "correct": controls.get("correct"),
        "refused": controls.get("refused"),
        "total": controls.get("total"),
        "trap_refused": traps.get("refused"),
        "trap_invented": traps.get("invented"),
        "trap_total": traps.get("total"),
        "wall_sec": record.get("wall_sec"),
    }


def decide(records: list[dict[str, Any]], *, model: str) -> dict[str, Any]:
    """Правило зафиксировано до прогона и считается только по строкам со статусом ok."""
    anchor = anchor_for_model(model)
    best = best_baseline()
    wanted = default_approach_ids()
    finished = [
        record
        for record in records
        if record.get("model") == model and record.get("status") == "ok" and record.get("approach") in wanted
    ]
    finished_ids = {record.get("approach") for record in finished}
    provisional = any(aid not in finished_ids for aid in wanted)

    def sort_key(record: dict[str, Any]) -> tuple:
        summary = _summary(record, "controls")
        traps = _summary(record, "traps")
        correct = int(summary.get("correct") or 0)
        trap_refused = int(traps.get("refused") or 0)
        wall = record.get("wall_sec")
        if isinstance(wall, bool) or not isinstance(wall, (int, float)):
            wall = float("inf")
        order = wanted.index(str(record.get("approach")))
        return (-correct, -trap_refused, float(wall), order)

    better = [record for record in finished if int(_summary(record, "controls").get("correct") or 0) > int(anchor["correct"])]
    ordered = sorted(better, key=sort_key)
    winner = ordered[0] if ordered else None
    return {
        "model": model,
        "anchor_id": anchor["id"],
        "anchor_correct": anchor["correct"],
        "anchor_refusals": anchor["refusals"],
        "best_id": best["id"],
        "best_correct": best["correct"],
        "provisional": provisional,
        "helped": winner is not None,
        "winner": None if winner is None else winner.get("approach"),
        "finished": [record.get("approach") for record in finished],
        "better_snapshots": [_snapshot(record) for record in ordered],
        "winner_snapshot": None if winner is None else _snapshot(winner),
    }


def explain(decision: dict[str, Any]) -> str:
    if not decision.get("finished"):
        return "Живых чисел по подходам нет, поэтому какой подход помог, пока не известно."
    head = "Прогнаны не все подходы. " if decision.get("provisional") else ""
    anchor_correct = decision["anchor_correct"]
    anchor_id = decision["anchor_id"]
    if not decision.get("helped"):
        return (
            head
            + f"Ни один законченный подход не набрал больше {anchor_correct} из {CONTROLS} "
            + f"(якорь дня 29 `{anchor_id}`). По этим числам приём качество не поднял."
        )
    winner = decision["winner_snapshot"]
    text = (
        head
        + f"Помог подход `{winner['approach']}`: {winner['correct']} из {winner['total']} "
        + f"против {anchor_correct} из {CONTROLS} у `{anchor_id}`. "
        + f"Отказы на ловушках: {winner['trap_refused']} из {winner['trap_total']}, "
        + f"выдумки: {winner['trap_invented']} из {winner['trap_total']}."
    )
    others = [
        item for item in decision.get("better_snapshots") or [] if item.get("approach") != winner.get("approach")
    ]
    if others:
        bits = ", ".join(f"`{item['approach']}` {item['correct']} из {item['total']}" for item in others)
        text += f" Тоже выше якоря: {bits}. Выбран `{winner['approach']}` по правилу выше."
    invented = winner.get("trap_invented") or 0
    if invented:
        text += " Выдумки на ловушках есть: модель местами отвечает там, где в корпусе ответа нет."
    if decision.get("anchor_id") != decision.get("best_id"):
        if int(winner["correct"]) > int(decision["best_correct"]):
            text += (
                f" Это также выше лучшего прогона дня 29 `{decision['best_id']}` "
                f"({decision['best_correct']} из {CONTROLS})."
            )
        else:
            text += (
                f" Лучший прогон дня 29 в целом остаётся `{decision['best_id']}`: "
                f"{decision['best_correct']} из {CONTROLS}."
            )
    return text


def render(payload: dict[str, Any] | None = None) -> str:
    data = payload or pending_runs()
    lines: list[str] = []
    lines.extend(_intro(data))
    lines.extend(_approaches())
    lines.extend(_baselines())
    lines.extend(_rule())
    lines.extend(_search(data))
    lines.extend(_commands())
    lines.extend(_runtime())
    lines.extend(_results(data))
    return "\n".join(lines).rstrip() + "\n"


def _intro(payload: dict[str, Any]) -> list[str]:
    host = payload.get("expected_host") or pending_runs()["expected_host"]
    ram = str(host.get("ram_gib")).replace(".", ",")
    return [
        "# День 29. Что помогает против отказа «Не знаю»",
        "",
        "День 29 на Windows-ПК автора (CPU, без видеокарты) почти везде отвечал «Не знаю». "
        "Лучший прогон, `size-7b-q3` на `qwen2.5:7b-instruct-q3_K_M`, дал 3 верных из 10 и 7 отказов. "
        "Смена формулировки промпта отказы не сняла: `prompt-norefuse` дал 1 из 10. "
        "Ожидаемый факт при этом лежал в найденных чанках у 9 вопросов из 10. "
        "У `q07-gemma` в чанках было имя модели, а строки «3 из 8» в выдаче не было. "
        "Это заметка автора о дне 29, не замер этого скрипта.",
        "",
        "Отказ в дне 28 проходит проверку JSON: `unknown=true` и ответ со словами «Не знаю» уже годный результат, "
        "поэтому второго захода нет. Этот каталог пробует другие ходы и не меняет оценку дней 24 и 28, "
        "не кладёт ожидаемые ответы в промпт и не переписывает `day29/runs.json` с `day29/report.md`.",
        "",
        "Живой прогон рассчитан на ту же машину: "
        f"{host.get('os')}, {host.get('cpu')}, {host.get('cpu_cores')} ядер, "
        f"около {ram} ГиБ RAM, {host.get('gpu')}, Ollama {host.get('ollama')}. "
        "Пока скрипт не отработал на ней, чисел способов в отчёте нет.",
        "",
    ]


def _approaches() -> list[str]:
    lines = [
        "## Подходы",
        "",
        f"Модель по умолчанию: `{DEFAULT_MODEL}`, окно `{NUM_CTX}`. "
        "Это лучший тег дня 29 и то же окно, что у базовых вариантов. "
        "Поиск тот же, что в дне 29: индекс `fixed`, режим `full`, без переформулировки и без облака.",
        "",
        "`qwen2.5:3b` и `qwen2.5:14b` в четвёрку по умолчанию не входят. "
        "3b удвоил бы время, 14b на CPU медленнее 7b и может не поместиться рядом с системой и эмбеддингами "
        "на машине около 15,5 ГиБ. Оба тега запускаются отдельно тем же скриптом, окно остаётся 4096. "
        "Если тега в Ollama нет, скрипт числа не записывает.",
        "",
    ]
    for item in APPROACHES:
        lines.append(f"- `{item['id']}`: {item['summary']}")
    lines.append("")
    lines.append(
        f"`top3` оставляет в промпте {TOP_K} первых чанка. "
        "Порог слабого контекста считается по полной выдаче: обрезка сама по себе отказ по порогу не включает."
    )
    lines.append("")
    lines.append(
        "Обычный текст (`plain` и второй шаг `quote-then-answer`) не проходит JSON-схему. "
        "В оценку дня 28 уходит поле answer: если модель всё же прислала JSON, из него берётся answer. "
        "Верность по-прежнему решает `answer_is_correct` дня 22/24: строки must, группы any_of и слова. "
        "Ловушка по-прежнему `classify_trap`: фраза отказа или пустой ответ, иначе выдумка."
    )
    lines.append("")
    return lines


def _baselines() -> list[str]:
    lines = [
        "## База дня 29",
        "",
        _BASELINE_NOTE,
        "",
        "| id | Модель | Верные | Отказы | Ловушки | Время | Примечание |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in DAY29_BASELINES:
        refusals = "не названо" if row["refusals"] is None else f"{row['refusals']} из {CONTROLS}"
        mark = f"{row['correct']} из {row['total']}"
        note = row["note"]
        lines.append(
            f"| `{row['id']}` | `{row['model']}` | {mark} | {refusals} | не измерялось | не приведено | {note} |"
        )
    lines.append("")
    return lines


def _rule() -> list[str]:
    best = best_baseline()
    return [
        "## Правило «помогло»",
        "",
        "Правило записано до прогона и считается по строкам со статусом ok.",
        "",
        "1. Верных ответов из 10 больше, чем у якоря дня 29 для этой же модели. "
        f"Для модели по умолчанию якорь `{best['id']}`: {best['correct']} из {CONTROLS}. "
        "Равенство с якорем помощью не считается.",
        "2. Среди таких больше отказов на ловушках из 5: меньше выдумок на вопросах, которых нет в корпусе.",
        "3. Затем меньше время подхода (секундомер вокруг всех вопросов этого способа, вместе с ловушками).",
        "4. Затем более ранний способ в списке: `retry-refuse`, `plain`, `top3`, `quote-then-answer`.",
        "",
        "Пока на модели по умолчанию нет всех четырёх способов со статусом ok, вывод предварительный. "
        "Для другого тега якорь - базовая строка дня 29 с тем же тегом. "
        "Если тега в дне 29 не было, якорь - лучший прогон, `size-7b-q3`.",
        "",
    ]


def _search(payload: dict[str, Any]) -> list[str]:
    lines = [
        "## Поиск и чанки",
        "",
        "Контрольные вопросы q01-q10 и ловушки t01-t05 берутся из `day24/questions.py`. "
        "Каждый вопрос в результате хранит chunk_id, source, section и ранг выдачи, "
        "а также список chunk_id, которые попали в промпт.",
        "",
    ]
    block = payload.get("retrieval") if isinstance(payload.get("retrieval"), dict) else None
    if not block:
        lines.append(
            "Сейчас чанков в этом отчёте нет: живой прогон их ещё не записал. "
            "Если в `day29/runs.json` уже лежит поиск контрольных вопросов, скрипт возьмёт его и не будет искать заново. "
            "Ловушки день 29 не сохранял, их поиск выполняется здесь тем же индексом и режимом. "
            "Повторный запуск способа поиск не повторяет. Заново: `--refresh-search`."
        )
    else:
        same = block.get("same_as_day29")
        if same is True:
            same_text = "отпечаток совпал с day29/runs.json"
        elif same is False:
            same_text = "отпечаток отличается от day29/runs.json"
        else:
            same_text = "в day29/runs.json отпечатка нет, сравнивать не с чем"
        lines.append(
            f"Источник контрольных чанков: `{block.get('controls_source')}`. "
            f"Источник ловушек: `{block.get('traps_source')}`. "
            f"Индекс `{block.get('index')}`, режим `{block.get('mode')}`. {same_text}."
        )
    lines.append("")
    return lines


def _commands() -> list[str]:
    lines = [
        "## Команды на Windows",
        "",
        "Из каталога `day29\\improve` (cmd и PowerShell, те же строки):",
        "",
        "```",
    ]
    lines.extend(commands())
    lines.extend(
        [
            "```",
            "",
            "Из корня репозитория, без перехода в каталог:",
            "",
            "```",
            "python -m unittest discover -s day29\\improve -p test_improve.py",
            "python day29\\improve\\check_improve.py --approach plain",
            "```",
            "",
            "Каждый `--approach` дописывает свой блок в `day29\\improve\\runs.json` и не стирает остальные. "
            "Ключ блока - способ и модель, поэтому прогон 3b не затирает прогон 7b. "
            "`--report-only` заново собирает `report.md` и Ollama не вызывает. "
            "Если Ollama не отвечает или тега нет, файл результатов не меняется.",
            "",
            "Модель `qwen2.5:7b-instruct-q3_K_M` в день 29 скачивалась так:",
            "",
            "```",
            "ollama pull qwen2.5:7b-instruct-q3_K_M",
            "```",
            "",
        ]
    )
    return lines


def _runtime() -> list[str]:
    low, high = CALL_MINUTES
    one_low = (CONTROLS + TRAPS) * low
    one_high = (CONTROLS + TRAPS) * high
    return [
        "## Сколько это может занять",
        "",
        "Это прикидка, не замер этого эксперимента. "
        f"Автор указывает около {GEN_TOKENS_PER_SEC} токенов в секунду у 7b на CPU. "
        "Промпты полного контекста в дне 28 занимали от 1734 до 2279 токенов, ответ дня 28 ограничен 768 токенами. "
        f"Один вызов 7b с таким промптом берём как {low}-{high} минуты "
        "(в дне 28 вопрос 3b в среднем занимал около 92 с, 7b на CPU медленнее). "
        f"Контрольных вопросов {CONTROLS}, ловушек {TRAPS}, вместе {CONTROLS + TRAPS} вызовов на однопроходный способ: "
        f"около {one_low}-{one_high} минут. Это `plain` и `top3` (`top3` ещё и короче по промпту).",
        "",
        "У `size-7b-q3` в дне 29 было 7 отказов из 10, поэтому `retry-refuse` часто делает второй вызов. "
        "`quote-then-answer` делает два шага, если цитата нашлась, и один, если модель сразу пишет НЕТ_ЦИТАТЫ. "
        "Для этих двух вилка около 45-120 минут.",
        "",
        "Все четыре подхода подряд: около 3-6 часов. Их можно запускать по одному и в конце собрать отчёт через `--report-only`. "
        "Таймаут одного запроса в скрипте: 900 секунд. Перед способом модель выгружается.",
        "",
    ]


def _results(payload: dict[str, Any]) -> list[str]:
    lines = ["## Результаты", ""]
    rows = records_of(payload)
    if not payload.get("live_run") or not rows:
        note = str(payload.get("note") or "").strip()
        lines.append(note or "Живого прогона улучшения не было.")
        lines.append("")
        lines.append(explain(decide([], model=DEFAULT_MODEL)))
        lines.append("")
        lines.append(
            "Таблицы верных ответов, отказов, ловушек и времени по способам нет: записывать в неё нечего. "
            "После прогона на Windows отчёт возьмёт цифры из `runs.json`."
        )
        lines.append("")
        return lines
    lines.append(_model_verdicts(rows))
    lines.append("")
    lines.extend(_result_table(rows))
    lines.extend(_chunk_section(rows))
    return lines


def _models(rows: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for record in rows:
        model = str(record.get("model") or "")
        if model and model not in found:
            found.append(model)
    if DEFAULT_MODEL in found:
        found.remove(DEFAULT_MODEL)
        found.insert(0, DEFAULT_MODEL)
    return found


def _model_verdicts(rows: list[dict[str, Any]]) -> str:
    parts = []
    for model in _models(rows):
        text = explain(decide(rows, model=model))
        parts.append(f"Модель `{model}`. {text}")
    return " ".join(parts)


def _cell_count(record: dict[str, Any], kind: str, field: str) -> str:
    if record.get("status") != "ok":
        return "нет прогона"
    summary = _summary(record, kind)
    value = summary.get(field)
    total = summary.get("total")
    if value is None or total is None:
        return "нет прогона"
    return f"{value} из {total}"


def _result_table(rows: list[dict[str, Any]]) -> list[str]:
    lines = [
        "| Способ | Модель | Верные | Отказы | Отказы на ловушках | Выдумки | Время | Вызовы |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    order = {aid: index for index, aid in enumerate(default_approach_ids())}
    ordered = sorted(rows, key=lambda record: (str(record.get("model")), order.get(str(record.get("approach")), 99)))
    for record in ordered:
        wall = record.get("wall_sec")
        if record.get("status") != "ok" or isinstance(wall, bool) or not isinstance(wall, (int, float)):
            wall_text = "нет замера" if record.get("status") == "ok" else "нет прогона"
        else:
            wall_text = f"{float(wall):.1f}".replace(".", ",") + " с"
        calls = _summary(record, "controls").get("model_calls")
        trap_calls = _summary(record, "traps").get("model_calls")
        if record.get("status") != "ok" or not isinstance(calls, int) or not isinstance(trap_calls, int):
            call_text = "нет прогона"
        else:
            call_text = str(calls + trap_calls)
        lines.append(
            "| `{approach}` | `{model}` | {correct} | {refused} | {trap_refused} | {invented} | {wall} | {calls} |".format(
                approach=record.get("approach"),
                model=record.get("model"),
                correct=_cell_count(record, "controls", "correct"),
                refused=_cell_count(record, "controls", "refused"),
                trap_refused=_cell_count(record, "traps", "refused"),
                invented=_cell_count(record, "traps", "invented"),
                wall=wall_text,
                calls=call_text,
            )
        )
    lines.append("")
    lines.append(
        "Время - секундомер способа целиком, контроль и ловушки вместе. "
        "Вызовы - сколько раз скрипт сходил в модель, включая повтор отказа и второй шаг цитаты. "
        "Верные и отказы контроля посчитаны `evaluate_control` дня 28. "
        "Отказы и выдумки ловушек посчитаны `evaluate_trap` дня 28."
    )
    lines.append("")
    return lines


def _file_name(source: str) -> str:
    text = (source or "").replace("\\", "/").rstrip("/")
    if not text:
        return ""
    return text.split("/")[-1]


def _chunk_section(rows: list[dict[str, Any]]) -> list[str]:
    lines = ["## Чанки по вопросам", ""]
    any_questions = False
    for record in rows:
        if record.get("status") not in {"ok", "error"}:
            continue
        blocks = []
        for kind in ("controls", "traps"):
            questions = (record.get(kind) or {}).get("questions") or []
            if isinstance(questions, list):
                blocks.extend(questions)
        if not blocks:
            continue
        any_questions = True
        lines.append(f"### `{record.get('approach')}` / `{record.get('model')}`")
        lines.append("")
        controls = _summary(record, "controls")
        if controls.get("evidence_in_retrieval") is not None and controls.get("total"):
            lines.append(
                "Факт из evidence нашёлся в чанках поиска у "
                f"{controls['evidence_in_retrieval']} из {controls['total']} контрольных вопросов. "
                "Это проверка текстов выдачи, не качество ответа."
            )
            lines.append("")
        for row in blocks:
            if not isinstance(row, dict):
                continue
            retrieved = []
            for item in row.get("retrieved") or []:
                if not isinstance(item, dict):
                    continue
                name = _file_name(str(item.get("source") or ""))
                label = str(item.get("chunk_id") or "")
                if name:
                    label = f"{label} ({name})"
                retrieved.append(f"{item.get('rank')}:{label}")
            prompt = ", ".join(str(item) for item in (row.get("prompt_chunk_ids") or [])) or "в промпт не входило"
            if row.get("kind") == "trap":
                if row.get("error"):
                    mark = "ошибка"
                elif row.get("refused"):
                    mark = "отказ"
                elif row.get("invented"):
                    mark = "выдумка"
                else:
                    mark = str(row.get("verdict") or "без пометки")
            else:
                mark = "верно" if row.get("correct") else "неверно"
                if row.get("refused"):
                    mark += ", отказ"
                if row.get("error"):
                    mark = "ошибка"
            found = "; ".join(retrieved) if retrieved else "нет"
            lines.append(f"- `{row.get('id')}`: {mark}. Поиск: {found}. В промпте: {prompt}.")
        lines.append("")
    if not any_questions:
        lines.append("Списка чанков нет.")
        lines.append("")
    return lines
