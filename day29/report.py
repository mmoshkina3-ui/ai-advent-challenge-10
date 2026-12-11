"""Текст отчёта только из runs.json и каталога вариантов. Выдуманных замеров здесь нет."""

from __future__ import annotations

from typing import Any

import paths
from metrics import aggregate_questions, format_bytes, format_seconds, format_tps
from choice import choose
from settings import (
    BASE_NUM_CTX,
    EXPECTED_HOST,
    LIBRARY_URL,
    QUESTIONS,
    RAM_CAP_BYTES,
    RAM_METHOD,
    RAM_TIE_RATIO,
    SPEED_TIE_RATIO,
    TTFT_METHOD,
    TTFT_TIE_RATIO,
    VARIANTS,
    default_variants,
    pulls,
)

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"

# Оси сравнения ссылаются на одни и те же id. База quant-3b-q4 входит в каждую ось.
QUANT_IDS = ("quant-3b-q4", "quant-3b-q8")
SIZE_IDS = ("size-0.5b-q4", "quant-3b-q4", "size-7b-q4", "size-7b-q3")
CONTEXT_IDS = ("ctx-2048", "quant-3b-q4", "ctx-8192")
PROMPT_IDS = ("quant-3b-q4", "prompt-short", "prompt-fewshot", "prompt-norefuse")


def pending_runs() -> dict[str, Any]:
    return {
        "day": 29,
        "live_run": False,
        "complete": False,
        "note": (
            "Живого прогона дня 29 не было. Скрипт на машине сборки Ollama с моделями не гонял. "
            "Числа верных ответов, RAM, токенов в секунду и времени до первого токена не подставлены."
        ),
        "expected_host": EXPECTED_HOST,
        "variants": {},
        "retrieval": None,
    }


def commands() -> list[str]:
    return [
        "python -m unittest test_day29.py",
        "python -m pip install -r ../day21/requirements.txt",
        "ollama pull qwen2.5:3b-instruct-q8_0",
        "ollama pull qwen2.5:7b-instruct-q3_K_M",
        "python check_opt.py",
        "python check_opt.py --variant quant-3b-q4 --variant quant-3b-q8",
        "python check_opt.py --variant size-0.5b-q4 --variant size-7b-q4 --variant size-7b-q3",
        "python check_opt.py --variant ctx-2048 --variant ctx-8192",
        "python check_opt.py --variant prompt-short --variant prompt-fewshot --variant prompt-norefuse",
        "python check_opt.py --variant ctx-32768",
        "python check_opt.py --report-only",
        "python check_opt.py --list",
    ]


def render(payload: dict[str, Any] | None = None) -> str:
    data = payload or pending_runs()
    lines: list[str] = []
    lines.extend(_intro(data))
    lines.extend(_plan())
    lines.extend(_method())
    lines.extend(_rule())
    lines.extend(_commands())
    if data.get("variants"):
        lines.extend(_results(data))
    else:
        lines.extend(_pending(data))
    return "\n".join(lines).rstrip() + "\n"


def _intro(payload: dict[str, Any]) -> list[str]:
    host = payload.get("expected_host") or EXPECTED_HOST
    return [
        "# День 29. Оптимизация локальной LLM",
        "",
        "Задача та же, что у локального RAG дня 28: индекс fixed дня 21, поиск дня 23 в режиме full, "
        "ответ через Ollama, строгая JSON-схема с источниками и дословными цитатами, "
        "10 контрольных вопросов q01-q10 из day24/questions.py, оценка дня 28. "
        "Код дней 21-28 не переписан: день 29 вызывает агент, схему и оценку дня 28.",
        "",
        "Переформулировка запроса выключена. Облако не вызывается. "
        "Поиск выполняется один раз, и все варианты получают одни и те же чанки. "
        "Меняются модель, квантование, num_ctx и шаблон промпта.",
        "",
        "Живой замер рассчитан на машину автора: "
        f"{host.get('os')}, {host.get('cpu')}, {host.get('cpu_cores')} ядер, "
        f"около {str(host.get('ram_gib')).replace('.', ',')} ГиБ RAM, {host.get('gpu')}, Ollama {host.get('ollama')}. "
        "Числа с другой машины в этот отчёт не подставляются.",
        "",
    ]


def _plan() -> list[str]:
    lines = [
        "## Варианты",
        "",
        "Базовый прогон один: `quant-3b-q4`, модель `qwen2.5:3b`, окно 4096, шаблон дня 28. "
        "Он же точка 3b Q4 в сравнении размеров, окно 4096 в сравнении контекста и базовый шаблон.",
        "",
        "Промпты полного контекста в runs.json дня 28 (поле prompt_eval_count у control_full) "
        "занимали от 1734 до 2279 токенов при num_ctx 32768. "
        f"Ответ ограничен num_predict дня 28. Окно {BASE_NUM_CTX} вмещает такой промпт и ответ. "
        "Окно 2048 короче длинных промптов. Окно 8192 даёт запас. "
        "Окно 32768 в полный прогон не входит: день 28 уже ходил в модель с этим окном из карточки, "
        "а для промпта около 2 тысяч токенов оно в основном растит KV-кэш. "
        "Его можно снять отдельно: `--variant ctx-32768`.",
        "",
        f"Размеры файлов ниже взяты из библиотеки Ollama ({LIBRARY_URL}), это не замер RAM.",
        "",
        "| id | Что сравниваем | Тег Ollama | Квант | Окно | Шаблон | Файл в библиотеке | Скачать |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in VARIANTS:
        pull = "да" if item["pull"] else "уже стоит"
        scope = "полный прогон" if item["default"] else "только по флагу"
        lines.append(
            "| "
            + " | ".join(
                [
                    f"`{item['id']}`",
                    scope,
                    f"`{item['model']}`",
                    item["quant"],
                    str(item["num_ctx"]),
                    item["template"],
                    item["library_size"],
                    pull,
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append("Короткие теги, которые уже стоят на машине автора, совпадают с явными Q4_K_M:")
    lines.append("")
    lines.append("- `qwen2.5:0.5b` и `qwen2.5:0.5b-instruct-q4_K_M`, digest a8b0c5157701, 398 МБ.")
    lines.append("- `qwen2.5:3b` и `qwen2.5:3b-instruct-q4_K_M`, digest 357c53fb659c, 1,9 ГБ.")
    lines.append("- `qwen2.5:7b` и `qwen2.5:7b-instruct-q4_K_M`, digest 845dbda0ea48, 4,7 ГБ.")
    lines.append("")
    lines.append("Скачать перед полным прогоном:")
    lines.append("")
    for item in pulls():
        lines.append(
            f"- `ollama pull {item['model']}` ({item['library_size']}, digest {item['library_digest']})."
        )
    lines.append("")
    lines.append(
        "Тег `qwen2.5:7b-instruct-q2_K` в библиотеке есть (digest 94ac6d14b93f, 3,0 ГБ). "
        "В матрицу он не входит: для пары «сильнее сжать большую модель» взят Q3_K_M."
    )
    lines.append("")
    lines.append("Шаблоны:")
    lines.append("")
    lines.append("- `base`: текст `build_messages` дня 28, без копии в день 29.")
    lines.append("- `short`: короткая инструкция. Схема по-прежнему уходит в поле format.")
    lines.append("- `fewshot`: базовый текст плюс один пример JSON. Код в примере DEMO-FORMAT-17, его нет в корпусе.")
    lines.append(
        "- `norefuse`: базовый текст плюс запрет писать «Не знаю», если факт уже лежит во фрагменте. "
        "В дне 28 на этих 10 вопросах локальная модель отказалась 8 раз из 10, хотя чанки находились."
    )
    lines.append("")
    return lines


def _method() -> list[str]:
    return [
        "## Как снимаются числа",
        "",
        TTFT_METHOD,
        "",
        RAM_METHOD,
        "",
        "Перед каждым вариантом скрипт читает /api/ps и каждой загруженной модели "
        "отправляет keep_alive 0 через выгрузку клиента дня 26 (POST /api/generate). "
        "Так пик памяти одного варианта не смешивается с весами предыдущего.",
        "",
        "Поиск пишется в runs.json. Следующий запуск отдельных вариантов берёт те же чанки, "
        "пока не передан `--refresh-search`. Вариант со другим отпечатком поиска в выбор не входит.",
        "",
    ]


def _rule() -> list[str]:
    if RAM_CAP_BYTES % (1024 ** 3) == 0:
        cap = f"{RAM_CAP_BYTES // 1024 ** 3} ГиБ"
    else:
        cap = format_bytes(RAM_CAP_BYTES)
    return [
        "## Правило выбора",
        "",
        "Правило записано в `choice.py` до прогона и считается по строкам runs.json. "
        "Оно не подстраивается под то, какой вариант оказался быстрее.",
        "",
        f"1. Берётся вариант с большим числом верных ответов из {QUESTIONS}. "
        "В зачёт идёт только статус ok: все 10 вопросов без ошибки транспорта.",
        f"2. Вариант, у которого большее из пика RSS и size /api/ps выше {cap}, откладывается. "
        "Потолок задан для машины около 15,5 ГиБ без дискретной видеокарты.",
        f"3. При равном числе верных остаётся меньший пик RSS процессов ollama/llama. "
        f"Если пика нет, сравнивается size из /api/ps. Разница до {int(RAM_TIE_RATIO * 100)}% считается ничьей.",
        f"4. Среди оставшихся выше скорость. Разница до {int(SPEED_TIE_RATIO * 100)}% считается ничьей.",
        f"5. Затем меньше медианное время до первого токена. Разница до {int(TTFT_TIE_RATIO * 100)}% считается ничьей.",
        "6. Если ничья сохранилась, берётся более ранний вариант в списке settings.VARIANTS "
        "(сначала уже стоящая 3b Q4 и базовый шаблон).",
        "",
        "Пока в runs.json нет всех вариантов полного прогона, выбор помечается как предварительный.",
        "",
    ]


def _commands() -> list[str]:
    lines = [
        "## Команды",
        "",
        "Из каталога `day29` на Windows (cmd и PowerShell, те же строки):",
        "",
        "```",
        *commands(),
        "```",
        "",
        "Полный прогон можно рвать на группы. Каждый `--variant` дописывает свой блок в тот же runs.json "
        "и не стирает остальные. `--report-only` заново собирает report.md и модель не вызывает.",
        "",
        "Оценка длительности, это не замер: в дне 28 один контрольный вопрос qwen2.5:3b "
        "в среднем занимал 92,47 с (окно 32768, с повторами формата). "
        "Десять вопросов на один вариант 3b тогда выходят около 15 минут. "
        "В полном прогоне шесть таких проходов на 3b Q4 (база, два окна, три шаблона), "
        "отдельно более тяжёлый 3b Q8, быстрый 0.5b и два прохода 7b. "
        "На CPU без видеокарты 7b обычно в несколько раз дольше 3b. "
        "Грубая вилка всего прогона: 3-5 часов, дольше, если формат уходит на повтор (до 3 попыток, как в дне 28). "
        "Таймаут одного запроса в скрипте 900 секунд.",
        "",
    ]
    return lines


def _pending(payload: dict[str, Any]) -> list[str]:
    note = payload.get("note") or "Живого прогона дня 29 не было."
    return [
        "## Результаты",
        "",
        note,
        "",
        "Таблицы «вариант, верные ответы, RAM, токены в секунду, время до первого токена» "
        "пока нет: записывать в неё нечего. После `python check_opt.py` отчёт возьмёт цифры из runs.json.",
        "",
        "Разделы, которые появятся по живым числам:",
        "",
        "- потеря качества при более грубом квантовании (3b Q4 против 3b Q8 и 7b Q4 против 7b Q3);",
        "- что выгоднее при нехватке памяти: сильнее сжать 7b или взять 3b либо 0.5b;",
        "- какое окно держит промпт, а какое уже режет;",
        "- какой шаблон прибавил верных ответов, а какой нет;",
        "- выбранная конфигурация: модель, квантование, окно, шаблон и цифры по правилу выше.",
        "",
    ]


def _results(payload: dict[str, Any]) -> list[str]:
    rows = _views(payload)
    fingerprint = ""
    retrieval = payload.get("retrieval") if isinstance(payload.get("retrieval"), dict) else {}
    if isinstance(retrieval, dict):
        fingerprint = str(retrieval.get("fingerprint") or "")
    comparable = []
    stale = []
    for row in rows:
        if row.get("status") != "ok":
            continue
        if fingerprint and row.get("retrieval_fingerprint") not in {None, "", fingerprint}:
            stale.append(row)
        else:
            comparable.append(row)
    decision = choose(comparable, default_ids=[item["id"] for item in default_variants()])
    lines = [
        "## Результаты",
        "",
        _run_banner(payload),
        "",
        "Таблица ниже собрана из questions в runs.json. Отдельное поле сводки, если оно разойдётся с вопросами, игнорируется.",
        "",
        "| Вариант | Верных | Пик RSS | size /api/ps | Токенов в секунду | До первого токена |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    _cell(row.get("title") or row.get("id")),
                    _score_cell(row),
                    format_bytes(row.get("peak_rss_bytes")) if row.get("status") == "ok" else _status_word(row),
                    format_bytes(row.get("ps_size_bytes")) if row.get("status") == "ok" else _status_word(row),
                    format_tps(row.get("tokens_per_second")) if row.get("status") == "ok" else _status_word(row),
                    format_seconds(row.get("ttft_sec")) if row.get("status") == "ok" else _status_word(row),
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(
        "Колонка «До первого токена» - медиана по вопросам. "
        "Первый вопрос после выгрузки включает загрузку весов."
    )
    lines.append("")
    cold_bits = []
    for row in comparable:
        if row.get("ttft_cold_sec") is None and row.get("ttft_warm_sec") is None:
            continue
        cold_bits.append(
            f"{row.get('id')}: холодный {format_seconds(row.get('ttft_cold_sec'))}, "
            f"тёплый {format_seconds(row.get('ttft_warm_sec'))}"
        )
    if cold_bits:
        lines.append("Холодный первый вопрос и медиана остальных: " + "; ".join(cold_bits) + ".")
        lines.append("")
    if fingerprint:
        lines.append(f"Отпечаток общего поиска: `{fingerprint}`.")
        lines.append("")
    if stale:
        names = ", ".join(str(row.get("id")) for row in stale)
        lines.append(
            f"Варианты сняты на другом поиске и в выбор не входят: {names}. "
            "Их чанки отличаются от текущего retrieval в runs.json."
        )
        lines.append("")
    lines.extend(_matrix(rows))
    by_id = {str(row.get("id")): row for row in rows}
    lines.extend(["## Потеря качества при более грубом квантовании", ""])
    lines.append(quant_advice(by_id.get("quant-3b-q4"), by_id.get("quant-3b-q8")))
    lines.append("")
    lines.append(coarse_7b_advice(by_id.get("size-7b-q4"), by_id.get("size-7b-q3")))
    lines.append("")
    lines.extend(["## Что выгоднее при нехватке памяти", ""])
    lines.append(memory_advice(by_id))
    lines.append("")
    lines.extend(["## Окно контекста", ""])
    lines.append(context_advice(by_id))
    lines.append("")
    lines.extend(["## Шаблоны", ""])
    lines.append(prompt_advice(by_id))
    lines.append("")
    lines.extend(["## Выбранная конфигурация", ""])
    lines.append(decision["reason"])
    lines.append("")
    winner = by_id.get(str(decision.get("id") or ""))
    if winner and winner.get("status") == "ok":
        lines.append(
            "Итоговая конфигурация: "
            f"модель `{winner.get('model')}`, квантование {winner.get('quant')}, "
            f"окно {winner.get('num_ctx')}, шаблон `{winner.get('template')}`."
        )
        lines.append("")
    for row in rows:
        if row.get("unload_error"):
            lines.append(f"Выгрузка перед `{row.get('id')}` не подтвердилась: {row.get('unload_error')}.")
        if row.get("realized_num_ctx_min") and isinstance(row.get("num_ctx"), int):
            if int(row["realized_num_ctx_min"]) < int(row["num_ctx"]):
                lines.append(
                    f"`{row.get('id')}` просил num_ctx {row.get('num_ctx')}, "
                    f"/api/ps сообщил context_length {row.get('realized_num_ctx_min')}."
                )
    if any(row.get("unload_error") for row in rows):
        lines.append("")
    return lines


def _run_banner(payload: dict[str, Any]) -> str:
    if not payload.get("live_run"):
        return "В файле есть записи вариантов, флаг live_run при этом пуст. Ниже только то, что лежит в questions."
    parts = []
    if payload.get("finished_at"):
        parts.append(f"Прогон записан {payload.get('finished_at')}.")
    if payload.get("ollama_version"):
        parts.append(f"Ollama {payload.get('ollama_version')}, хост {payload.get('ollama_host') or ''}.")
    hardware = payload.get("hardware") if isinstance(payload.get("hardware"), dict) else {}
    if hardware:
        cpu = hardware.get("cpu_model") or "процессор не назван"
        cores = hardware.get("cpu_count")
        ram = format_bytes(hardware.get("mem_total_bytes"))
        parts.append(f"Машина прогона: {cpu}, ядер {cores}, RAM {ram}.")
    if payload.get("complete"):
        parts.append("Полный набор вариантов со статусом ok есть.")
    else:
        parts.append("Полный набор ещё не собран, выбор ниже предварительный, если не сказано иное.")
    return " ".join(parts) if parts else "Живой прогон записан частично."


def _views(payload: dict[str, Any]) -> list[dict[str, Any]]:
    stored = payload.get("variants") if isinstance(payload.get("variants"), dict) else {}
    rows = []
    seen: set[str] = set()
    for item in VARIANTS:
        record = stored.get(item["id"]) if isinstance(stored.get(item["id"]), dict) else None
        if record is None and not item["default"]:
            continue
        if record is None:
            rows.append(_not_run(item))
            seen.add(item["id"])
            continue
        rows.append(_normalize(record, item))
        seen.add(item["id"])
    for vid, record in stored.items():
        if vid in seen or not isinstance(record, dict):
            continue
        rows.append(_normalize(record, {"id": vid, "title": record.get("title") or vid}))
    return rows


def _not_run(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item["id"],
        "title": item["title"],
        "model": item["model"],
        "quant": item["quant"],
        "num_ctx": item["num_ctx"],
        "template": item["template"],
        "status": "not_run",
        "correct": None,
        "total": None,
        "questions": [],
    }


def _normalize(record: dict[str, Any], item: dict[str, Any]) -> dict[str, Any]:
    questions = record.get("questions") if isinstance(record.get("questions"), list) else []
    summary = aggregate_questions(questions) if questions else {}
    status = str(record.get("status") or "not_run")
    total = summary.get("total") if questions else None
    if status == "ok" and total != QUESTIONS:
        status = "incomplete"
    row = {
        "id": record.get("id") or item.get("id"),
        "title": record.get("title") or item.get("title") or record.get("id"),
        "model": record.get("model") or item.get("model"),
        "quant": record.get("quant") or item.get("quant"),
        "num_ctx": record.get("num_ctx") if record.get("num_ctx") is not None else item.get("num_ctx"),
        "template": record.get("template") or item.get("template"),
        "status": status,
        "error": record.get("error") or "",
        "unload_error": record.get("unload_error") or "",
        "retrieval_fingerprint": record.get("retrieval_fingerprint"),
        "peak_rss_bytes": record.get("peak_rss_bytes"),
        "ps_size_bytes": record.get("ps_size_bytes"),
        "realized_num_ctx_min": record.get("realized_num_ctx_min"),
        "questions": questions,
    }
    for key in (
        "correct",
        "total",
        "refused",
        "overflow",
        "fit",
        "format_ok",
        "tokens_per_second",
        "ttft_sec",
        "ttft_cold_sec",
        "ttft_warm_sec",
        "prompt_eval_mean",
    ):
        row[key] = summary.get(key) if questions else None
    return row


def _score_cell(row: dict[str, Any]) -> str:
    if row.get("status") != "ok":
        return _status_word(row)
    correct = row.get("correct")
    total = row.get("total")
    if not isinstance(correct, int) or not isinstance(total, int):
        return "нет замера"
    return f"{correct}/{total}"


def _status_word(row: dict[str, Any]) -> str:
    status = row.get("status")
    if status == "missing_model":
        return "нет модели"
    if status == "not_run":
        return "ещё не прогнан"
    if status == "error":
        return "ошибка"
    if status == "incomplete":
        return "не закончен"
    if status == "ok":
        return "ок"
    return "нет замера"


def _cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ")


def _ready(row: dict[str, Any] | None) -> bool:
    return bool(row) and row.get("status") == "ok" and isinstance(row.get("correct"), int)


def _missing_line(left_id: str, right_id: str, left: dict[str, Any] | None, right: dict[str, Any] | None) -> str:
    parts = []
    for vid, row in ((left_id, left), (right_id, right)):
        if not _ready(row):
            word = _status_word(row or {"status": "not_run"})
            detail = (row or {}).get("error") or ""
            extra = f" ({detail})" if detail else ""
            parts.append(f"`{vid}`: {word}{extra}")
    return "Сравнить нечем. " + "; ".join(parts) + "."


def quant_advice(q4: dict[str, Any] | None, q8: dict[str, Any] | None) -> str:
    if not _ready(q4) or not _ready(q8):
        return _missing_line("quant-3b-q4", "quant-3b-q8", q4, q8)
    c4 = int(q4["correct"])
    c8 = int(q8["correct"])
    delta = c4 - c8
    lines = [
        f"Верных у 3b Q4_K_M: {c4} из {q4.get('total')}. "
        f"Верных у 3b Q8_0: {c8} из {q8.get('total')}. "
        f"Разница Q4 минус Q8: {delta}.",
        f"Пик RSS: Q4_K_M {format_bytes(q4.get('peak_rss_bytes'))}, Q8_0 {format_bytes(q8.get('peak_rss_bytes'))}. "
        f"size /api/ps: Q4_K_M {format_bytes(q4.get('ps_size_bytes'))}, Q8_0 {format_bytes(q8.get('ps_size_bytes'))}.",
        f"Скорость: Q4_K_M {format_tps(q4.get('tokens_per_second'))}, Q8_0 {format_tps(q8.get('tokens_per_second'))}. "
        f"До первого токена: Q4_K_M {format_seconds(q4.get('ttft_sec'))}, Q8_0 {format_seconds(q8.get('ttft_sec'))}.",
    ]
    if delta > 0:
        lines.append(f"На этих вопросах более грубое Q4_K_M дало на {delta} верных ответов больше, чем Q8_0.")
    elif delta == 0:
        lines.append("Число верных ответов совпало: более точное Q8_0 на этих 10 вопросах качества не прибавило.")
    else:
        lines.append(f"Q4_K_M потерял {-delta} верных ответов относительно Q8_0.")
    return " ".join(lines)


def coarse_7b_advice(q4: dict[str, Any] | None, q3: dict[str, Any] | None) -> str:
    if not _ready(q4) or not _ready(q3):
        return _missing_line("size-7b-q4", "size-7b-q3", q4, q3)
    a = int(q4["correct"])
    b = int(q3["correct"])
    lines = [
        f"Верных у 7b Q4_K_M: {a} из {q4.get('total')}. "
        f"Верных у 7b Q3_K_M: {b} из {q3.get('total')}. "
        f"Разница Q3 минус Q4: {b - a}.",
        f"Пик RSS: Q4_K_M {format_bytes(q4.get('peak_rss_bytes'))}, Q3_K_M {format_bytes(q3.get('peak_rss_bytes'))}. "
        f"Скорость: Q4_K_M {format_tps(q4.get('tokens_per_second'))}, Q3_K_M {format_tps(q3.get('tokens_per_second'))}.",
    ]
    if b < a:
        lines.append(f"Переход 7b с Q4_K_M на Q3_K_M убрал {a - b} верных ответов.")
    elif b == a:
        lines.append("На 7b Q3_K_M сохранил то же число верных ответов, что Q4_K_M.")
    else:
        lines.append(f"На 7b Q3_K_M дал на {b - a} верных ответов больше, чем Q4_K_M.")
    return " ".join(lines)


def memory_advice(by_id: dict[str, dict[str, Any]]) -> str:
    order = ["size-7b-q4", "size-7b-q3", "quant-3b-q4", "size-0.5b-q4"]
    ready = [by_id[vid] for vid in order if _ready(by_id.get(vid))]
    missing = [vid for vid in order if not _ready(by_id.get(vid))]
    lines = []
    if missing:
        lines.append("В четвёрке нет замера: " + ", ".join(f"`{vid}`" for vid in missing) + ".")
    if len(ready) < 2:
        lines.append("Пару «сжать 7b или взять модель меньше» посчитать рано.")
        return " ".join(lines)
    bits = [
        f"{row.get('id')} {row.get('correct')}/{row.get('total')}, RSS {format_bytes(row.get('peak_rss_bytes'))}"
        for row in ready
    ]
    lines.append("Числа четвёрки: " + "; ".join(bits) + ".")
    q3 = by_id.get("size-7b-q3")
    small = by_id.get("quant-3b-q4")
    if _ready(q3) and _ready(small):
        lines.append(
            f"7b Q3_K_M: {q3.get('correct')} верных, RSS {format_bytes(q3.get('peak_rss_bytes'))}, "
            f"size {format_bytes(q3.get('ps_size_bytes'))}. "
            f"3b Q4_K_M: {small.get('correct')} верных, RSS {format_bytes(small.get('peak_rss_bytes'))}, "
            f"size {format_bytes(small.get('ps_size_bytes'))}."
        )
        if int(q3["correct"]) > int(small["correct"]):
            lines.append(
                f"Сжатая 7b дала на {int(q3['correct']) - int(small['correct'])} верных ответов больше, чем 3b Q4."
            )
        elif int(q3["correct"]) == int(small["correct"]):
            lines.append("Число верных у сжатой 7b и у 3b Q4 совпало. Дальше решает память по правилу выбора.")
        else:
            lines.append(
                f"3b Q4 дала на {int(small['correct']) - int(q3['correct'])} верных ответов больше, чем 7b в Q3_K_M."
            )
    tiny = by_id.get("size-0.5b-q4")
    if _ready(tiny) and _ready(small):
        lines.append(
            f"0.5b Q4: {tiny.get('correct')} верных, RSS {format_bytes(tiny.get('peak_rss_bytes'))}. "
            f"Против 3b Q4 это {int(tiny['correct']) - int(small['correct'])} верных (0.5b минус 3b)."
        )
    return " ".join(lines)


def context_advice(by_id: dict[str, dict[str, Any]]) -> str:
    lines = []
    for vid, label in (
        ("ctx-2048", "Окно 2048"),
        ("quant-3b-q4", "Окно 4096, базовый вариант"),
        ("ctx-8192", "Окно 8192"),
    ):
        row = by_id.get(vid)
        if not _ready(row):
            lines.append(f"{label}: {_status_word(row or {'status': 'not_run'})}.")
            continue
        lines.append(
            f"{label}: верных {row.get('correct')} из {row.get('total')}, "
            f"промпт влез у {row.get('fit')}, не влез у {row.get('overflow')}, "
            f"средний prompt_eval_count {row.get('prompt_eval_mean') if row.get('prompt_eval_mean') is not None else 'нет замера'}, "
            f"RSS {format_bytes(row.get('peak_rss_bytes'))}, скорость {format_tps(row.get('tokens_per_second'))}."
        )
    narrow = by_id.get("ctx-2048")
    mid = by_id.get("quant-3b-q4")
    wide = by_id.get("ctx-8192")
    if _ready(narrow) and _ready(mid):
        lines.append(
            f"Разница верных, окно 2048 минус окно 4096: {int(narrow['correct']) - int(mid['correct'])}."
        )
    if _ready(wide) and _ready(mid):
        lines.append(
            f"Разница верных, окно 8192 минус окно 4096: {int(wide['correct']) - int(mid['correct'])}."
        )
    return " ".join(lines)


def prompt_advice(by_id: dict[str, dict[str, Any]]) -> str:
    base = by_id.get("quant-3b-q4")
    if not _ready(base):
        return "Базовый шаблон ещё не прогнан, сравнивать не с чем."
    lines = [
        f"Базовый шаблон дня 28: верных {base.get('correct')} из {base.get('total')}, "
        f"отказов {base.get('refused')}, формат принят у {base.get('format_ok')}."
    ]
    for vid, label in (
        ("prompt-short", "Короткий шаблон"),
        ("prompt-fewshot", "Шаблон с примером"),
        ("prompt-norefuse", "Шаблон без лишнего отказа"),
    ):
        other = by_id.get(vid)
        if not _ready(other):
            lines.append(f"{label}: {_status_word(other or {'status': 'not_run'})}.")
            continue
        delta = int(other["correct"]) - int(base["correct"])
        gained, lost = _flipped(base.get("questions") or [], other.get("questions") or [])
        lines.append(
            f"{label}: верных {other.get('correct')} из {other.get('total')}, "
            f"разница с базой {delta}, отказов {other.get('refused')} "
            f"(у базы {base.get('refused')}), формат принят у {other.get('format_ok')}."
        )
        if gained:
            lines.append(f"{label} добавил верные: {', '.join(gained)}.")
        if lost:
            lines.append(f"{label} потерял верные: {', '.join(lost)}.")
        if not gained and not lost:
            lines.append(f"Список верных вопросов у шаблона «{label}» совпал с базой.")
    return " ".join(lines)


def _flipped(base_questions: list[dict[str, Any]], other_questions: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    base_map = {str(item.get("id")): item.get("correct") is True for item in base_questions}
    other_map = {str(item.get("id")): item.get("correct") is True for item in other_questions}
    gained = [qid for qid, flag in other_map.items() if flag and not base_map.get(qid)]
    lost = [qid for qid, flag in other_map.items() if base_map.get(qid) and not flag]
    return gained, lost


def _matrix(rows: list[dict[str, Any]]) -> list[str]:
    ready = [row for row in rows if row.get("status") == "ok" and row.get("questions")]
    if not ready:
        return []
    ids = []
    for row in ready:
        for question in row.get("questions") or []:
            qid = str(question.get("id") or "")
            if qid and qid not in ids:
                ids.append(qid)
    if not ids:
        return []
    header = "| Вопрос | " + " | ".join(str(row.get("id")) for row in ready) + " |"
    sep = "| --- | " + " | ".join("---" for _ in ready) + " |"
    lines = ["### По вопросам", "", header, sep]
    for qid in ids:
        cells = []
        for row in ready:
            flag = None
            for question in row.get("questions") or []:
                if question.get("id") == qid:
                    flag = question.get("correct")
                    break
            if flag is True:
                cells.append("да")
            elif flag is False:
                cells.append("нет")
            else:
                cells.append("н/д")
        lines.append("| " + qid + " | " + " | ".join(cells) + " |")
    lines.append("")
    return lines
