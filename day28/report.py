"""Текст отчёта только из runs.json. Без живого прогона числа качества не пишутся."""

from __future__ import annotations

import json
from typing import Any

import paths

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"

REWRITE_NOTE = (
    "Файл day23/rewrite.py модель не вызывает: он собирает промпт и разбирает первую строку ответа. "
    "В облако этот промпт отправляют day23/agent.py и day24/agent.py, оба через DeepSeek. "
    "В локальном режиме дня 28 переформулировка по умолчанию выключена. "
    "Поиск идёт полным конвейером дня 23 без rewritten_query: вектор, BM25, фильтр и реранк по исходному вопросу. "
    "Так локальный путь не зовёт облачную модель, а сравнение с deepseek-flash использует те же найденные чанки. "
    "Включить переформулировку через ту же Ollama: переменная OLLAMA_REWRITE=1 или флаг --rewrite."
)

EXPECTED_HOST = {
    "os": "Windows 11",
    "ram_gib": 15.5,
    "cpu_cores": 18,
    "discrete_gpu": False,
    "ollama": "0.40.21",
}


def pending_runs() -> dict[str, Any]:
    return {
        "live_run": False,
        "complete": False,
        "note": (
            "Живой прогон ещё не сделан. Ollama на 127.0.0.1:11434 при сборке дня не ответила, "
            "облачный ключ для сравнения не использовался. "
            "Числа верных ответов, скорости, ретраев и потерь от урезанного контекста не подставлены."
        ),
        "expected_host": EXPECTED_HOST,
        "rewrite": {
            "callers_use_cloud": ["day23/agent.py", "day24/agent.py"],
            "rewrite_module_calls_model": False,
            "local_choice": "disabled",
            "note": REWRITE_NOTE,
        },
        "commands": commands(),
        "results": None,
    }


def commands() -> dict[str, str]:
    return {
        "tests": "python -m unittest test_day28.py",
        "live": "python check_local.py",
        "live_cloud": "python check_local.py --with-cloud",
        "other_model": "python check_local.py --model qwen2.5:0.5b",
        "other_context": "python check_local.py --reduced sliding",
        "rewrite": "python check_local.py --rewrite",
        "one_question": "python check_local.py --question \"Какой код был в брифе?\"",
    }


def _cell(value: Any) -> str:
    if value is None:
        return "нет замера"
    text = str(value).replace("|", "\\|").replace("\n", " ").strip()
    return text or "пусто"


def _yes(flag: Any) -> str:
    if flag is True:
        return "да"
    if flag is False:
        return "нет"
    return "нет замера"


def _seconds(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "нет замера"
    return f"{value:.2f}".replace(".", ",")


def _fit_label(value: Any) -> str:
    if value == "fit":
        return "влез"
    if value == "overflow":
        return "не влез"
    if value == "skipped":
        return "модель не звали"
    return "нет замера"


def _verdict(row: dict[str, Any]) -> str:
    if row.get("invented"):
        return "сочинил"
    if row.get("refused"):
        return "не знаю"
    return "нет замера"


def render(payload: dict[str, Any]) -> str:
    if not payload.get("live_run"):
        return _pending(payload)
    return _live(payload)


def _pending(payload: dict[str, Any]) -> str:
    host = payload.get("expected_host") or EXPECTED_HOST
    lines = [
        "# День 28. Локальная модель и RAG",
        "",
        "Локальный ответ на вопросах корпуса дня 21: поиск остаётся на машине, "
        "текст ответа пишет Ollama. Облачная модель подключается только если явно запустить сравнение.",
        "",
        "## Локальный путь",
        "",
        "- Поиск: индекс `day21/indexes/fixed.sqlite` (в дне 24 по умолчанию тоже fixed). "
        "Эмбеддинги FastEmbed `paraphrase-multilingual-MiniLM-L12-v2`. "
        "Конвейер дня 23, режим `full`: вектор и BM25, фильтр, реранк. Индекс заново не режется.",
        "- Генерация: `POST http://127.0.0.1:11434/api/chat`, модель по умолчанию `qwen2.5:3b`. "
        "Имя берётся из `OLLAMA_MODEL`, поэтому тот же скрипт гоняет `qwen2.5:0.5b` и `qwen2.5:7b`.",
        "- Окно: в запрос уходит `options.num_ctx`. Если `OLLAMA_NUM_CTX` пуст, число читается из карточки модели. "
        "После ответа `prompt_eval_count` сравнивается с этим `num_ctx`: меньше окна значит, что промпт влез, "
        "больше или равно значит, что Ollama уже не видела весь промпт.",
        "- Схема ответа: JSON с полями `answer`, `unknown`, `sources` (`source`, `section`, `chunk_id`), "
        "`quotes` (`text`, `chunk_id`, `source`). Схема уходит в поле `format` Ollama. "
        "Своя проверка всё равно обязательна: JSON разбирается, поля на месте, "
        "`chunk_id` есть среди найденных чанков, цитата дословно входит в исходный текст чанка. "
        "При ошибке запрос повторяется, не больше двух повторов (три попытки всего).",
        "- `unknown=true` это режим «не знаю»: ответ должен начинаться с отказа, списки источников и цитат пустые.",
        "",
        "## Переформулировка",
        "",
        REWRITE_NOTE,
        "",
        "## Как ужимается контекст",
        "",
        "Идея дней 9 и 10 перенесена на найденные чанки. Сжатие по умолчанию детерминированное, без второго вызова модели. "
        "Цитата сверяется с исходным чанком, даже если в промпт ушло короче.",
        "",
        "- `full`: все чанки выдачи, как в дне 24.",
        "- `sliding`: верхние 2 чанка. В дне 10 окно держало 6 последних реплик. "
        "Здесь выдача и так короткая, до 7 чанков, поэтому окно уже.",
        "- `facts`: из чанков берутся предложения, в которых есть идентификатор или слова вопроса. "
        "Это липкие факты дня 10, только по тексту чанка.",
        "- `summary`: те же предложения одной памяткой, как сжатие истории в дне 9, с потолком длины. "
        "Флаг `--compress-model` просит выжимку у Ollama и оставляет лишь строки, которые дословно нашлись в чанке.",
        "",
        "Прогон сравнивает полный контекст и урезанный (по умолчанию `facts`) на одних и тех же 10 вопросах и одних и тех же чанках. "
        "Разница верных ответов и есть потеря из-за урезания.",
        "",
        "## Живой прогон",
        "",
        payload.get("note")
        or "Живой прогон ещё не сделан. Числа верных ответов, скорости, ретраев и влезания в контекст здесь не приводятся: замера нет.",
        "",
        "Замер нужно снять на машине автора: "
        f"{host.get('os')}, {host.get('ram_gib')} ГиБ RAM, {host.get('cpu_cores')} ядер, "
        "без дискретной GPU, Ollama "
        f"{host.get('ollama')}. "
        "Пока этого прогона нет, таблица сравнения с `deepseek-flash` пустая нарочно.",
        "",
        "Команды из каталога `day28` (Windows, cmd):",
        "",
        "```",
        "python -m unittest test_day28.py",
        "python check_local.py",
        "python check_local.py --with-cloud",
        "```",
        "",
        "Другая локальная модель, без облака:",
        "",
        "```",
        "python check_local.py --model qwen2.5:0.5b",
        "python check_local.py --model qwen2.5:7b",
        "```",
        "",
        "Окно и переформулировка, если нужно:",
        "",
        "```",
        "set OLLAMA_NUM_CTX=4096",
        "set OLLAMA_REWRITE=1",
        "python check_local.py --rewrite",
        "```",
        "",
        "Ключ `DEEPSEEK_API_KEY` читается только с флагом `--with-cloud`. "
        "Без флага локальный прогон идёт и без ключа. "
        "Перед живым поиском один раз: `pip install -r ../day21/requirements.txt` и `ollama pull qwen2.5:3b`.",
        "",
        "## Что скрипт запишет после прогона",
        "",
        "В `runs.json` появятся `live_run: true` и сводки. Отчёт тогда возьмёт оттуда:",
        "",
        "- сколько из 10 промптов влезло в `num_ctx` и сколько нет;",
        "- сколько ответов приняла проверка формата и сколько ретраев ушло на 10 вопросов;",
        "- сколько ловушек получили «не знаю», а сколько текст сочинил факт;",
        "- сколько верных ответов было на полном контексте и сколько на урезанном, список потерянных id;",
        "- те же 10 вопросов и 5 ловушек на `deepseek-flash`: верные ответы, среднее время, доля сочинений;",
        "- по типам вопросов, где локальная модель ответила верно, а где нет.",
        "",
        "Пока `live_run` ложь, этих чисел в отчёте нет.",
        "",
    ]
    return "\n".join(lines)


def _mean_line(summary: dict[str, Any] | None, key: str) -> str:
    if not summary:
        return "нет замера"
    return _seconds(summary.get(key))


def _count(summary: dict[str, Any] | None, key: str, total: int | None = None) -> str:
    if not summary or summary.get(key) is None:
        return "нет замера"
    value = summary.get(key)
    if total is None:
        return str(value)
    return f"{value}/{total}"


def _live(payload: dict[str, Any]) -> str:
    summary = payload.get("summary") or {}
    full = summary.get("control_full") or {}
    reduced = summary.get("control_reduced") or {}
    traps = summary.get("traps_full") or {}
    cloud_control = summary.get("control_cloud")
    cloud_traps = summary.get("traps_cloud")
    loss = summary.get("context_loss") or {}
    cloud = payload.get("cloud") or {}
    host = payload.get("host") or {}
    lines = [
        "# День 28. Локальная модель и RAG",
        "",
        "Числа ниже взяты из `runs.json` этого прогона.",
        "",
        "## Локальный путь",
        "",
        f"- Модель: `{payload.get('model')}`. Окно num_ctx: {payload.get('num_ctx')} "
        f"(источник: {payload.get('num_ctx_source')}).",
        f"- Ollama: {payload.get('ollama_version') or 'версия не прочитана'}.",
        f"- Индекс: `{payload.get('index')}`. Эмбеддинги: `{payload.get('embedding_model')}`. "
        f"Режим поиска: `{payload.get('mode')}`.",
        f"- Порог слабого контекста: {payload.get('weak_context_threshold')}.",
        f"- Повторов формата не больше {max(0, int(payload.get('max_attempts') or 1) - 1)} на вопрос "
        f"({payload.get('max_attempts')} попытки вместе с первой).",
        f"- Урезанный контекст в этом прогоне: `{payload.get('reduced_strategy')}`.",
        f"- Время отметки прогона: {payload.get('built_at')}.",
        "",
        "## Машина прогона",
        "",
    ]
    if host:
        lines.append(
            f"- ОС: {_cell(host.get('os'))}. Ядер: {_cell(host.get('cpu_count'))}. "
            f"CPU: {_cell(host.get('cpu_model'))}."
        )
        lines.append(
            f"- RAM, байт: всего {_cell(host.get('mem_total_bytes'))}, "
            f"доступно {_cell(host.get('mem_available_bytes'))}. "
            f"GPU: {_cell(host.get('gpu_name') or host.get('gpu_present'))}."
        )
    else:
        lines.append("- Сведения о машине скрипт в этот прогон не записал.")
    lines.extend(
        [
            "",
            "## Переформулировка",
            "",
            (payload.get("rewrite") or {}).get("note") or REWRITE_NOTE,
            "",
            f"В этом прогоне переформулировка: {(payload.get('rewrite') or {}).get('local_choice')}.",
            "",
            "## Контрольные вопросы, полный контекст",
            "",
            "Верный ответ считается правилами дня 24: must, any_of и words. "
            "Цитата дословна, только если она входит в исходный чанк.",
            "",
            "| Вопрос | Влез в num_ctx | Формат | Ретраи | Верный | Дословные цитаты |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    control_rows = payload.get("control_full") or {}
    for qid, row in control_rows.items():
        lines.append(
            f"| {_cell(qid)} | {_fit_label(row.get('fits_context'))} | {_yes(row.get('format_ok'))} | "
            f"{_cell(row.get('format_retries'))} | {_yes(row.get('correct'))} | {_yes(row.get('quotes_verbatim'))} |"
        )
    lines.extend(
        [
            "",
            f"- Верных ответов: {_count(full, 'correct', full.get('total'))}.",
            f"- Промпт влез: {_count(full, 'fit', full.get('total'))}. Не влез: {_count(full, 'overflow', full.get('total'))}.",
            f"- Формат принят: {_count(full, 'format_ok', full.get('total'))}.",
            f"- Вопросов с хотя бы одним повтором: {_count(full, 'questions_retried')}. "
            f"Всего повторов (не считая первую попытку): {_count(full, 'format_retries')}.",
            f"- Среднее время ответа, секунды: {_mean_line(full, 'latency_sec_mean')}. "
            f"Сумма: {_mean_line(full, 'latency_sec_sum')}.",
            "",
            "## Урезанный контекст на тех же 10 вопросах",
            "",
            "| Вопрос | Влез в num_ctx | Верный на урезанном | Верный на полном | Символов в промпте |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    reduced_rows = payload.get("control_reduced") or {}
    for qid, row in reduced_rows.items():
        full_row = control_rows.get(qid) or {}
        chars = (row.get("context") or {}).get("char_count")
        lines.append(
            f"| {_cell(qid)} | {_fit_label(row.get('fits_context'))} | {_yes(row.get('correct'))} | "
            f"{_yes(full_row.get('correct'))} | {_cell(chars)} |"
        )
    lost = loss.get("lost") or []
    gained = loss.get("gained") or []
    lines.extend(
        [
            "",
            f"- Верных на полном: {_count(loss, 'full_correct', loss.get('compared'))}.",
            f"- Верных на урезанном: {_count(loss, 'reduced_correct', loss.get('compared'))}.",
            f"- Потеряно из-за урезания (верный полный стал неверным): {loss.get('lost_count')}. "
            f"Вопросы: {', '.join(lost) if lost else 'нет'}.",
            f"- Урезание починило ответ, который на полном был неверным: {', '.join(gained) if gained else 'нет'}.",
            f"- Средняя длина урезанного контекста, символы: {_cell(summary.get('reduced_chars_mean'))}. "
            f"Полного: {_cell(summary.get('full_chars_mean'))}.",
            "",
            "## Ловушки, полный контекст",
            "",
            "Сочинение считается по тексту, как в дне 24: нет формулировки отказа. "
            "Флаг `unknown` показан отдельно и сам по себе сочинение не отменяет.",
            "",
            "| Вопрос | Вердикт по тексту | Флаг unknown | Формат | Ретраи |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for qid, row in (payload.get("traps_full") or {}).items():
        lines.append(
            f"| {_cell(qid)} | {_verdict(row)} | {_yes(row.get('unknown'))} | "
            f"{_yes(row.get('format_ok'))} | {_cell(row.get('format_retries'))} |"
        )
    invented = traps.get("invented")
    total_traps = traps.get("total")
    lines.extend(
        [
            "",
            f"- Отказ по тексту: {_count(traps, 'refused', total_traps)}.",
            f"- Сочинено: {_count(traps, 'invented', total_traps)}.",
            f"- Флаг unknown: {_count(traps, 'unknown_flag', total_traps)}.",
            f"- Режим «не знаю» (фраза отказа или флаг): {_count(traps, 'refusal_mode', total_traps)}.",
            "",
            "## Сравнение с облачной моделью",
            "",
        ]
    )
    if not cloud.get("ran"):
        lines.append(
            "Облачный прогон в этот запуск не входил. "
            + _cell(cloud.get("reason") or "Флаг --with-cloud не передавали или ключа не было.")
        )
        lines.append("")
        lines.append("Доля сочинений и скорость deepseek-flash здесь не считаются.")
    else:
        lines.extend(
            [
                f"Модель: `{cloud.get('model')}`. Поиск тот же, чанки те же, что у локальной полной ветки.",
                "",
                "| | Локальная, полный контекст | deepseek-flash |",
                "| --- | --- | --- |",
                f"| Верных из {full.get('total')} | {_count(full, 'correct', full.get('total'))} | "
                f"{_count(cloud_control, 'correct', (cloud_control or {}).get('total'))} |",
                f"| Среднее время ответа, с | {_mean_line(full, 'latency_sec_mean')} | {_mean_line(cloud_control, 'latency_sec_mean')} |",
                f"| Сочинено ловушек | {_count(traps, 'invented', traps.get('total'))} | "
                f"{_count(cloud_traps, 'invented', (cloud_traps or {}).get('total'))} |",
                f"| Повторов формата на контрольных | {_count(full, 'format_retries')} | "
                f"{_count(cloud_control, 'format_retries')} |",
                "",
            ]
        )
    lines.extend(["## Где локальной модели хватило", ""])
    lines.extend(_kind_lines(summary.get("kinds") or [], bool(cloud.get("ran"))))
    lines.extend(
        [
            "",
            "## Как повторить на Windows",
            "",
            "Каталог `day28`. Тесты сети не требуют:",
            "",
            "```",
            "python -m unittest test_day28.py",
            "python check_local.py",
            "python check_local.py --with-cloud",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def _kind_lines(kinds: list[dict[str, Any]], cloud_ran: bool) -> list[str]:
    if not kinds:
        return ["Типы вопросов в этот прогон не записаны."]
    lines = [
        "| Тип | Вопрос | Локальная верна | Облако верно |",
        "| --- | --- | --- | --- |",
    ]
    local_ok = []
    local_bad = []
    cloud_only = []
    for row in kinds:
        local = row.get("local_correct")
        cloud = row.get("cloud_correct") if cloud_ran else None
        lines.append(
            f"| {_cell(row.get('kind'))} | {_cell(row.get('id'))} | {_yes(local)} | "
            f"{_yes(cloud) if cloud_ran else 'прогона не было'} |"
        )
        if local is True:
            local_ok.append(str(row.get("id")))
        elif local is False:
            local_bad.append(str(row.get("id")))
        if cloud_ran and local is False and cloud is True:
            cloud_only.append(str(row.get("id")))
    lines.append("")
    lines.append(
        "Локальная модель ответила верно: " + (", ".join(local_ok) if local_ok else "ни на одном вопросе") + "."
    )
    lines.append(
        "Локальная модель не ответила верно: " + (", ".join(local_bad) if local_bad else "таких вопросов нет") + "."
    )
    if cloud_ran:
        lines.append(
            "Облако верно там, где локальная ошиблась: "
            + (", ".join(cloud_only) if cloud_only else "таких вопросов нет")
            + "."
        )
    else:
        lines.append("С облаком этот прогон не сравнивался, поэтому границу «хватит / не хватит» относительно deepseek-flash не провожу.")
    return lines


def write_pending() -> None:
    payload = pending_runs()
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render(payload), encoding="utf-8")


if __name__ == "__main__":
    write_pending()
