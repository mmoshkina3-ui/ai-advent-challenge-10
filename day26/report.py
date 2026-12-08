"""Текст отчёта дня 26 из runs.json. Числа только из переданного прогона."""

from __future__ import annotations

from measure import (
    SLOW_WALL_SECONDS,
    context_boundary,
    find_run,
    max_ps_size,
    model_size_boundary,
    peak_rss,
)


def render_report(runs: dict) -> str:
    hardware = runs.get("hardware") or {}
    stack = runs.get("stack") or {}
    models = runs.get("models") or []
    lines: list[str] = [
        "# День 26. Локальная языковая модель",
        "",
        "Модель запущена на этой машине, без облачного API и без ключа. "
        "Все числа ниже взяты из `runs.json`: это замер данного прогона, не оценка и не цифра из документации.",
        "",
        "## Что установлено",
        "",
        f"- Стек: {stack.get('name') or 'ollama'} {stack.get('version') or 'н/д'}.",
        f"- Адрес HTTP: `{stack.get('host') or 'http://127.0.0.1:11434'}`.",
        f"- CLI: {stack.get('cli_version') or 'н/д'}.",
        "- Модели семейства Qwen2.5. Одна линейка, чтобы сравнивать размер, а не разные архитектуры.",
        "- Веса лежат в каталоге Ollama (обычно `~/.ollama/models`). В git их нет: см. `day26/.gitignore`.",
        f"- Прогон: {runs.get('started_at') or 'н/д'} - {runs.get('finished_at') or 'н/д'}.",
        "",
        "## Железо",
        "",
        _hardware_block(hardware, models),
        "",
        "## Как вызвать модель",
        "",
        _call_block(runs, stack),
        "",
        "## Три запроса разной сложности",
        "",
        _prompts_block(runs, models),
        "",
        "## Таблица замеров",
        "",
        "Размер файла - поле `size` из `GET /api/tags`. "
        "Пик RAM - сумма рабочей памяти процессов ollama и llama-server, максимальная за время запроса "
        "(на Linux это VmRSS, на Windows Working Set, выборка несколько раз в секунду). "
        "Память по Ollama - поле `size` из `GET /api/ps` после ответа, как его считает сам сервер. "
        "Токены в секунду - `eval_count / eval_duration` из ответа API на тёплом коротком запросе. "
        "Загрузка - поле `load_duration`: первый запрос после выгрузки модели и следующий такой же запрос.",
        "",
        _summary_table(models),
        "",
        _failed_load_note(models),
        "",
        "## Первый запуск и повторный",
        "",
        _load_block(models),
        "",
        "## Короткий запрос и длинный",
        "",
        _length_block(models),
        "",
        "## Где модель перестаёт работать",
        "",
        _limits_block(models),
        "",
        "## Подробные запуски",
        "",
        _details_table(models),
        "",
        "## Как повторить",
        "",
        "Нужен запущенный локальный сервер и скачанные модели. Ключ не нужен.",
        "",
        "```",
        "ollama serve",
        "ollama pull qwen2.5:0.5b",
        "ollama pull qwen2.5:3b",
        "ollama pull qwen2.5:7b",
        "ollama pull qwen2.5:14b",
        "ollama pull qwen2.5:32b",
        "cd day26",
        "python -m unittest test_measure.py",
        "python bench.py",
        "python bench.py --extend",
        "```",
        "",
        "Тесты проверяют разбор ответов, скорость, память и границу. Живой вызов модели они не качают: "
        "если сервера нет, сетевой тест пропускается. Числа в `runs.json` сняты командами `python bench.py` и затем `python bench.py --extend`.",
        "",
    ]
    return "\n".join(lines)


def fmt_float(value, digits: int = 1) -> str:
    if not isinstance(value, (int, float)):
        return "н/д"
    return f"{value:.{digits}f}".replace(".", ",")


def fmt_bytes(value) -> str:
    if not isinstance(value, int) or value < 0:
        return "н/д"
    gib = value / (1024 ** 3)
    if gib >= 1:
        return fmt_float(gib, 2) + " ГиБ"
    return fmt_float(value / (1024 ** 2), 1) + " МиБ"


def _with_period(text: str) -> str:
    if not text or text == "н/д" or text.endswith((".", "!", "?", "»")):
        return text
    return text + "."


def cell(text: str, limit: int = 240) -> str:
    flat = " ".join((text or "").split()).replace("|", "/")
    if not flat:
        return "н/д"
    if len(flat) > limit:
        return flat[: limit - 3] + "..."
    return flat


def _hardware_block(hardware: dict, models: list[dict]) -> str:
    if hardware.get("gpu_present"):
        gpu = "есть NVIDIA"
    elif hardware.get("gpu_name"):
        gpu = "нет NVIDIA, есть " + str(hardware.get("gpu_name"))
    else:
        gpu = "нет NVIDIA"
    balloon = hardware.get("balloon") or {}
    lines = [
        "| Параметр | Значение |",
        "| --- | --- |",
        f"| CPU | {cell(str(hardware.get('cpu_model') or 'н/д'), 120)} |",
        f"| Ядер | {hardware.get('cpu_count') if hardware.get('cpu_count') else 'н/д'} |",
        f"| RAM всего | {fmt_bytes(hardware.get('mem_total_bytes'))} |",
        f"| RAM available на старте | {fmt_bytes(hardware.get('mem_available_bytes'))} |",
        f"| Swap | {fmt_bytes(hardware.get('swap_total_bytes'))} |",
        f"| GPU | {gpu} |",
        f"| ОС | {cell(str(hardware.get('os') or 'н/д'), 80)} |",
        f"| Ядро | {cell(str(hardware.get('kernel') or 'н/д'), 80)} |",
    ]
    if balloon:
        lines.append(
            f"| Balloon гипервизора на старте | {fmt_bytes(balloon.get('inflated_bytes'))} "
            f"({balloon.get('inflated_pages')} страниц по 4 КиБ) |"
        )
        lines.append("")
        lines.append(
            "Часть RAM держит balloon гипервизора, поэтому available заметно меньше MemTotal. "
            "Ollama смотрит на available и может отказаться грузить модель ещё до реального OOM."
        )
    later = _balloon_later(hardware, models)
    if later:
        lines.append("")
        lines.append(later)
    return "\n".join(lines)


def _balloon_later(hardware: dict, models: list[dict]) -> str:
    start = ((hardware.get("balloon") or {}).get("inflated_bytes")) or 0
    if not isinstance(start, int) or start <= 0:
        return ""
    for model in models:
        pressure = model.get("memory_pressure") or {}
        after = (pressure.get("balloon_after") or {}).get("inflated_bytes")
        if isinstance(after, int) and after < start:
            return (
                f"К попытке `{model.get('name')}` balloon стал {fmt_bytes(after)}, "
                f"MemAvailable был {fmt_bytes(pressure.get('mem_available_before_bytes'))}."
            )
    return ""


def _failed_load_note(models: list[dict]) -> str:
    notes = []
    for model in models:
        if model.get("loaded") or not model.get("attempted"):
            continue
        run = next((item for item in model.get("runs") or [] if item.get("status") != "ok"), None)
        error = ((run or {}).get("error") or model.get("error") or "")
        status = (run or {}).get("status") or ""
        if status == "timeout" or error.lower().startswith("timeout"):
            notes.append(
                f"У `{model.get('name')}` ответ не пришёл: запрос оборвался по таймауту "
                f"через {fmt_float((run or {}).get('wall_seconds'), 2)} с. "
                f"Пик RAM за это время {fmt_bytes((run or {}).get('peak_rss_bytes'))}."
            )
            continue
        if "allocat" in error.lower():
            notes.append(
                f"У `{model.get('name')}` процесс не разложил веса: {cell(error, 240)}"
            )
            continue
        if error:
            notes.append(f"У `{model.get('name')}` запуск не удался: {cell(error, 240)}")
    return "\n\n".join(notes)


def _call_block(runs: dict, stack: dict) -> str:
    host = stack.get("host") or "http://127.0.0.1:11434"
    model = _primary_name(runs)
    cli = runs.get("cli") or {}
    command = cli.get("command") or ["ollama", "run", model, "Столица Франции? Ответь одним словом."]
    shown = " ".join(str(part) for part in command)
    answer = cell(cli.get("answer") or "", 300)
    status = cli.get("status") or "н/д"
    lines = [
        "CLI (неинтерактивно, с таймингами в stderr):",
        "",
        "```",
        shown,
        "```",
        "",
        f"Статус CLI в этом прогоне: {status}. Ответ: {_with_period(answer)} "
        f"Время по нашим часам: {fmt_float(cli.get('wall_seconds'), 2)} с.",
        "",
        "HTTP, тот же короткий вопрос. `stream: false`, чтобы в одном JSON были и текст, и тайминги:",
        "",
        "```",
        f"curl {host}/api/generate -d '{{",
        f'  "model": "{model}",',
        '  "prompt": "Столица Франции? Ответь одним словом.",',
        '  "stream": false,',
        '  "options": {"num_ctx": 2048, "num_predict": 24, "temperature": 0, "seed": 1}',
        "}'",
        "```",
        "",
        "Выгрузка модели из памяти перед холодным замером: "
        f"`curl {host}/api/generate -d '{{\"model\":\"{model}\",\"keep_alive\":0}}'`.",
    ]
    verbose = cli.get("verbose") or {}
    if verbose:
        lines.extend(
            [
                "",
                "Разбор `--verbose` (это вывод CLI, не подставленные числа): "
                f"загрузка {fmt_float(verbose.get('load_seconds'), 2)} с, "
                f"генерация {fmt_float(verbose.get('eval_tokens_per_second'), 2)} ток/с, "
                f"токенов ответа {verbose.get('eval_count') if verbose.get('eval_count') is not None else 'н/д'}.",
            ]
        )
    return "\n".join(lines)


def _prompts_block(runs: dict, models: list[dict]) -> str:
    model = _primary_model(models)
    if model is None:
        return "Живых ответов нет: ни одна модель не ответила."
    lines = [
        f"Ответы ниже сняты с `{model.get('name')}` "
        f"({model.get('parameter_size') or 'размер в параметрах не указан'}, "
        f"{model.get('quantization') or 'квантизация не указана'}). "
        "Короткий факт и рассуждение - разные задачи. Третий запрос просит связный длинный текст.",
        "",
        "| Запрос | Сложность | Токенов запроса | Токенов ответа | ток/с | Секунд всего | Ответ |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    mapping = (
        ("short-warm", "short", "короткий факт"),
        ("reason", "reason", "рассуждение"),
        ("long-gen", "long-gen", "длинная генерация"),
    )
    titles = {item.get("id"): item for item in runs.get("prompts") or []}
    for run_id, prompt_id, fallback in mapping:
        run = find_run(model, run_id) or find_run(model, "short-cold" if run_id == "short-warm" else run_id)
        meta = titles.get(prompt_id) or {}
        title = meta.get("title") or fallback
        if run is None:
            lines.append(f"| {title} | н/д | н/д | н/д | н/д | н/д | запуска не было |")
            continue
        lines.append(
            "| {title} | {complexity} | {prompt_n} | {eval_n} | {tps} | {total} | {answer} |".format(
                title=title,
                complexity=meta.get("complexity") or run.get("prompt_id") or "н/д",
                prompt_n=_num(run.get("prompt_eval_count")),
                eval_n=_num(run.get("eval_count")),
                tps=fmt_float(run.get("eval_tokens_per_second"), 2),
                total=fmt_float(run.get("total_seconds"), 2),
                answer=cell(run.get("answer") or run.get("error") or "", 180),
            )
        )
    lines.append("")
    reason = find_run(model, "reason")
    long_gen = find_run(model, "long-gen")
    if reason and reason.get("answer"):
        lines.append("Ответ на рассуждение целиком:")
        lines.append("")
        lines.append(cell(reason.get("answer") or "", 1200))
        lines.append("")
    if long_gen and long_gen.get("answer"):
        lines.append("Начало длинного ответа (полный текст в `runs.json`):")
        lines.append("")
        lines.append(cell(long_gen.get("answer") or "", 700))
        lines.append("")
    cold = None if model is None else find_run(model, "short-cold")
    warm = None if model is None else find_run(model, "short-warm")
    if cold and warm and cell(cold.get("answer") or "", 80) != cell(warm.get("answer") or "", 80):
        lines.append(
            "Короткий ответ не один и тот же. Холодный HTTP: "
            f"«{cell(cold.get('answer') or '', 80)}». Тёплый HTTP, по нему в таблице ток/с: "
            f"«{cell(warm.get('answer') or '', 80)}». "
            "В HTTP переданы temperature 0 и seed 1. CLI seed не получает, его ответ выше отдельно."
        )
        lines.append("")
    if reason and "11" not in (reason.get("answer") or ""):
        lines.append(
            "Проверка смысла задачи: 8 - 3 + 6 = 11. В ответе 0.5B числа 11 нет, "
            "модель ошиблась. На цифры скорости это не влияет."
        )
        lines.append("")
    return "\n".join(lines).rstrip()


def _summary_table(models: list[dict]) -> str:
    lines = [
        "| Модель | Параметры | Квантизация | Файл на диске | Пик RAM (RSS) | Память по Ollama | ток/с | Загрузка, первый | Загрузка, следующий |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    if not models:
        lines.append("| н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д |")
        return "\n".join(lines)
    for model in models:
        cold = _load_run(model)
        warm = find_run(model, "short-warm")
        speed_run = warm or cold
        rss, rss_id = peak_rss(model)
        rss_text = fmt_bytes(rss)
        if rss_id:
            rss_text += f" ({rss_id})"
        lines.append(
            "| {name} | {params} | {quant} | {disk} | {rss} | {ps} | {tps} | {cold} | {warm} |".format(
                name=model.get("name") or "н/д",
                params=model.get("parameter_size") or "н/д",
                quant=model.get("quantization") or "н/д",
                disk=fmt_bytes(model.get("disk_size_bytes")),
                rss=rss_text,
                ps=fmt_bytes(max_ps_size(model)),
                tps=fmt_float(None if speed_run is None else speed_run.get("eval_tokens_per_second"), 2),
                cold=fmt_float(None if cold is None else cold.get("load_seconds"), 2),
                warm=fmt_float(None if warm is None else warm.get("load_seconds"), 2),
            )
        )
    return "\n".join(lines)


def _load_block(models: list[dict]) -> str:
    chunks = []
    for model in models:
        cold = _load_run(model)
        warm = find_run(model, "short-warm")
        name = model.get("name") or "модель"
        if cold is None and warm is None:
            if model.get("error"):
                chunks.append(f"`{name}`: холодный запуск не удался. Ошибка: {cell(model.get('error') or '', 400)}")
            continue
        cold_load = None if cold is None else cold.get("load_seconds")
        warm_load = None if warm is None else warm.get("load_seconds")
        cold_wall = None if cold is None else cold.get("wall_seconds")
        warm_wall = None if warm is None else warm.get("wall_seconds")
        sentence = (
            f"`{name}`: поле load у первого запроса {fmt_float(cold_load, 3)} с "
            f"(всего по API {fmt_float(None if cold is None else cold.get('total_seconds'), 2)} с, "
            f"по нашим часам {fmt_float(cold_wall, 2)} с), "
            f"у следующего {fmt_float(warm_load, 3)} с "
            f"(всего по API {fmt_float(None if warm is None else warm.get('total_seconds'), 2)} с, "
            f"по нашим часам {fmt_float(warm_wall, 2)} с)."
        )
        if isinstance(cold_load, (int, float)) and isinstance(warm_load, (int, float)):
            if warm_load < cold_load:
                sentence += " Повторный запрос обошёлся без такой же загрузки весов."
            else:
                sentence += " Повторный load не стал меньше первого: модель, скорее всего, грузилась заново."
        pressure = model.get("memory_pressure")
        if isinstance(pressure, dict):
            taken = pressure.get("allocated_bytes")
            if taken == 0:
                sentence += (
                    " Перед повтором balloon уже был пуст, дополнительно память не занимали. "
                    f"MemAvailable оставался {fmt_bytes(pressure.get('mem_available_before_bytes'))}."
                )
            else:
                sentence += (
                    " Перед повтором заняли и отпустили "
                    f"{fmt_bytes(taken)} анонимной памяти. "
                    f"MemAvailable до: {fmt_bytes(pressure.get('mem_available_before_bytes'))}, "
                    f"пока память держали: {fmt_bytes(pressure.get('mem_available_held_bytes'))}, "
                    f"после: {fmt_bytes(pressure.get('mem_available_after_bytes'))}."
                )
            before_b = (pressure.get("balloon_before") or {}).get("inflated_bytes")
            after_b = (pressure.get("balloon_after") or {}).get("inflated_bytes")
            if before_b is not None or after_b is not None:
                sentence += f" Balloon до: {fmt_bytes(before_b)}, после: {fmt_bytes(after_b)}."
            if pressure.get("error"):
                sentence += " Ошибка выделения: " + cell(str(pressure.get("error")), 200)
        failed_cold = find_run(model, "short-cold")
        retry = find_run(model, "short-retry")
        if failed_cold and failed_cold.get("status") != "ok":
            sentence += " Первый холодный запуск: " + cell(failed_cold.get("error") or failed_cold.get("status") or "", 300) + "."
        if retry:
            sentence += (
                f" Повтор после давления на память: статус {retry.get('status')}, "
                f"load {fmt_float(retry.get('load_seconds'), 3)} с."
            )
            if retry.get("error"):
                sentence += " Ошибка повтора: " + cell(retry.get("error") or "", 300) + "."
        chunks.append(sentence)
    if not chunks:
        return "Пары холодный/тёплый запуск нет."
    return "\n\n".join(chunks)


def _length_block(models: list[dict]) -> str:
    model = _primary_model(models)
    if model is None:
        return "Сравнивать длину запроса не с чем: рабочая модель не ответила."
    warm = find_run(model, "short-warm") or find_run(model, "short-cold")
    long_prompt = find_run(model, "long-prompt")
    long_gen = find_run(model, "long-gen")
    lines = [f"Модель `{model.get('name')}`. Скорость генерации и скорость чтения запроса считаются отдельно."]
    if warm and long_gen:
        lines.append(
            f"Короткий запрос: генерация {fmt_float(warm.get('eval_tokens_per_second'), 2)} ток/с "
            f"на { _num(warm.get('eval_count')) } токенах ответа, "
            f"чтение запроса {fmt_float(warm.get('prompt_tokens_per_second'), 2)} ток/с "
            f"({_num(warm.get('prompt_eval_count'))} токенов). "
            f"Длинная генерация: {fmt_float(long_gen.get('eval_tokens_per_second'), 2)} ток/с "
            f"на {_num(long_gen.get('eval_count'))} токенах ответа, "
            f"всего {fmt_float(long_gen.get('total_seconds'), 2)} с."
        )
    if warm and long_prompt:
        lines.append(
            f"Длинный вход при том же порядке контекста: "
            f"{_num(long_prompt.get('prompt_eval_count'))} токенов запроса за "
            f"{fmt_float(_ns_seconds(long_prompt.get('prompt_eval_duration_ns')), 2)} с, "
            f"это {fmt_float(long_prompt.get('prompt_tokens_per_second'), 2)} ток/с. "
            f"Генерация на этом запросе: {fmt_float(long_prompt.get('eval_tokens_per_second'), 2)} ток/с. "
            f"Секретное слово в ответе: {'да' if long_prompt.get('needle_hit') else 'нет'} "
            f"(«{cell(long_prompt.get('answer') or '', 40)}»). "
        )
    fill = None if model is None else find_run(model, "ctx-fill-8192")
    if fill:
        lines.append(
            f"Ещё длиннее, num_ctx 8192: {_num(fill.get('prompt_eval_count'))} токенов запроса за "
            f"{fmt_float(_ns_seconds(fill.get('prompt_eval_duration_ns')), 2)} с "
            f"({fmt_float(fill.get('prompt_tokens_per_second'), 2)} ток/с), "
            f"всего {fmt_float(fill.get('wall_seconds'), 2)} с. "
            f"Секретное слово: {'да' if fill.get('needle_hit') else 'нет'} "
            f"(«{cell(fill.get('answer') or '', 40)}»)."
        )
    if len(lines) == 1:
        lines.append("Длинных запусков в прогоне нет.")
    return "\n\n".join(lines)


def _limits_block(models: list[dict]) -> str:
    lines = []
    size_limit = model_size_boundary(models)
    if size_limit["largest_ok_name"]:
        lines.append(
            f"Самая большая модель, которая ответила: `{size_limit['largest_ok_name']}` "
            f"({size_limit['largest_ok_parameter_size'] or 'параметры не указаны'}, "
            f"файл {fmt_bytes(size_limit['largest_ok_disk_size_bytes'])})."
        )
    else:
        lines.append("Ни одна модель не дала успешного ответа.")
    if size_limit["first_failure_name"]:
        lines.append(
            f"Первая модель, которая не заработала: `{size_limit['first_failure_name']}` "
            f"({size_limit['first_failure_parameter_size'] or 'параметры не указаны'}, "
            f"файл {fmt_bytes(size_limit['first_failure_disk_size_bytes'])}). "
            f"Ошибка: {cell(size_limit['first_failure_error'], 500)}"
        )
        if size_limit["first_failure_memory"]:
            lines.append("По тексту ошибки это упор в память.")
    else:
        lines.append("Отдельного отказа по размеру модели в этом прогоне нет.")
    lines.append("")
    lines.append("Контекст увеличивали флагом `num_ctx`. Смена `num_ctx` заставляет Ollama выделить кэш заново, поэтому в этих строках снова видна загрузка.")
    lines.append("")
    any_ladder = False
    for model in models:
        ladder_rows = [run for run in model.get("runs") or [] if run.get("ladder")]
        if not ladder_rows:
            continue
        any_ladder = True
        name = model.get("name")
        boundary = context_boundary(ladder_rows)
        tried = ", ".join(_ladder_label(run) for run in ladder_rows)
        declared = model.get("context_length")
        declared_text = f" В карточке модели контекст {declared} токенов." if isinstance(declared, int) else ""
        lines.append(f"`{name}`, проверенные шаги: {tried}.{declared_text}")
        if boundary is None:
            last = ladder_rows[-1]
            lines.append(
                f"На этих длинах обрыва не было. Последний шаг `{last.get('id')}`: "
                f"статус {last.get('status')}, {fmt_float(last.get('wall_seconds'), 1)} с, "
                f"пик RSS {fmt_bytes(last.get('peak_rss_bytes'))}."
            )
        else:
            lines.append(
                f"Граница на num_ctx {boundary.get('num_ctx')} (запуск `{boundary.get('run_id')}`, "
                f"{boundary.get('note') or 'без пометки'}): { _kind_text(boundary.get('kind')) }. "
                f"Время {fmt_float(boundary.get('wall_seconds'), 1)} с. "
                f"Токенов запроса: {_num(boundary.get('prompt_eval_count'))}."
            )
            if boundary.get("kind") == "capped":
                if boundary.get("context_note"):
                    lines.append(cell(boundary.get("context_note") or "", 400))
                else:
                    lines.append(
                        f"Сервер оставил контекст { _num(boundary.get('realized_num_ctx')) }, "
                        f"а в запросе было { _num(boundary.get('num_ctx')) }. "
                        "Ответ при этом пришёл, но это не тот размер контекста."
                    )
            if boundary.get("error"):
                lines.append(f"Текст ошибки: {cell(boundary.get('error') or '', 500)}")
            if boundary.get("memory"):
                lines.append("Ошибка похожа на нехватку памяти.")
        lines.append("")
    if not any_ladder:
        lines.append("Лестницу контекста в прогоне не запускали.")
    return "\n".join(lines).rstrip()


def _details_table(models: list[dict]) -> str:
    lines = [
        "| Запуск | Модель | num_ctx | Токены запроса | Токены ответа | ток/с ответа | ток/с запроса | Загрузка, с | Всего, с | Пик RSS | Статус |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    empty = True
    for model in models:
        for run in model.get("runs") or []:
            empty = False
            status = run.get("status") or "н/д"
            if run.get("context_honored") is False:
                status = f"{status}, контекст остался {_num(run.get('realized_num_ctx'))}"
            elif run.get("error") and status != "ok":
                error_text = cell(run.get("error") or "", 80)
                if error_text.lower().startswith(str(status).lower()):
                    status = error_text
                else:
                    status = status + ": " + error_text
            lines.append(
                "| {id} | {name} | {ctx} | {pin} | {out} | {etps} | {ptps} | {load} | {total} | {rss} | {status} |".format(
                    id=run.get("id") or "н/д",
                    name=model.get("name") or "н/д",
                    ctx=_num(run.get("num_ctx")),
                    pin=_num(run.get("prompt_eval_count")),
                    out=_num(run.get("eval_count")),
                    etps=fmt_float(run.get("eval_tokens_per_second"), 2),
                    ptps=fmt_float(run.get("prompt_tokens_per_second"), 2),
                    load=fmt_float(run.get("load_seconds"), 2),
                    total=fmt_float(run.get("total_seconds"), 2),
                    rss=fmt_bytes(run.get("peak_rss_bytes")),
                    status=status,
                )
            )
    if empty:
        lines.append("| н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д | н/д |")
    return "\n".join(lines)


def _load_run(model: dict) -> dict | None:
    cold = find_run(model, "short-cold")
    retry = find_run(model, "short-retry")
    if cold and cold.get("status") == "ok":
        return cold
    if retry and retry.get("status") == "ok":
        return retry
    return cold or retry


def _primary_model(models: list[dict]) -> dict | None:
    for model in models:
        if model.get("role") == "small" and model.get("loaded"):
            return model
    for model in models:
        if model.get("loaded"):
            return model
    return models[0] if models else None


def _primary_name(runs: dict) -> str:
    model = _primary_model(runs.get("models") or [])
    if model and model.get("name"):
        return str(model["name"])
    return "qwen2.5:0.5b"


def _ladder_label(run: dict) -> str:
    run_id = str(run.get("id") or "")
    ctx = run.get("num_ctx")
    if "fill" in run_id:
        return f"{run_id} (длинный текст, num_ctx {ctx})"
    return str(ctx)


def _kind_text(kind: str | None) -> str:
    if kind == "slow":
        return f"заметно медленно, порог {fmt_float(SLOW_WALL_SECONDS, 0)} с по нашим часам"
    if kind == "timeout":
        return "таймаут запроса"
    if kind == "failed":
        return "ошибка"
    if kind == "capped":
        return "запрошенный num_ctx не применился"
    return kind or "н/д"


def _num(value) -> str:
    if value is None:
        return "н/д"
    return str(value)


def _ns_seconds(value) -> float | None:
    if not isinstance(value, int):
        return None
    return value / 1_000_000_000
