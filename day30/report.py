"""Отчёт дня 30. Пока прогона нет, числа в текст не подставляются."""

from __future__ import annotations

from typing import Any

from cost import money
from paths import OFFLINE_REPORT_PATH, OFFLINE_RUNS_PATH, REPORT_PATH, RUNS_PATH
from questions import catalog
from settings import PRICE_SOURCE

BUCKET_TITLE = {
    "simple": "простой",
    "complex": "сложный",
    "long": "длинный",
    "private": "личный",
}


def pending_runs() -> dict[str, Any]:
    return {
        "status": "not_run",
        "note": (
            "Живой прогон 20 запросов на Windows-ПК автора ещё не выполнен. "
            "Доли локальных запросов, стоимости и объёма данных в этом файле нет."
        ),
        "questions": len(catalog()),
    }


def pending_offline() -> dict[str, Any]:
    return {
        "status": "not_run",
        "note": (
            "Офлайн-сценарий на Windows-ПК автора ещё не выполнен. "
            "Что увидел бы пользователь, здесь не придумано."
        ),
    }


def _rule_lines() -> list[str]:
    return [
        "Правило записано в `policy.py`. В промпт модели оно не входит: `prompts.py` собирает один и тот же JSON-запрос и для Ollama, и для DeepSeek.",
        "",
        "1. Личные или внутренние данные (почта, телефон, паспорт, ИНН, СНИЛС, номер карты, ключ `sk-` или Bearer, слова «конфиденциально», «внутренний документ», «персональные данные») остаются на устройстве. Провал проверки облако не открывает.",
        "2. Сети нет или на странице включён офлайн: отвечает только локальная модель. Если запрос длинный, сложный или проверка не прошла, рядом с ответом написано, что облако было бы нужно.",
        "3. Запрос длиннее 3500 символов или набирает порог сложности (два вопросительных знака или маркер вроде «сравни», «проанализируй», «разбери по пунктам»), личных данных нет и сеть есть: запрос сразу идёт в облако, локальная модель его не считает.",
        "4. Остальные запросы сначала идут в локальную модель. Проверка смотрит JSON, пустой и обрезанный ответ, дословную цитату, отказ «не знаю» там, где ответ должен быть, и ожидаемый факт. Не прошла: тот же текст уходит в облако через сервер.",
        "",
        "Ключ DeepSeek читает только процесс сервера, из `day02/.env` или `day30/.env`. Браузер ходит на `http://127.0.0.1:8770`. В HTML и JSON страницы ключа нет.",
        "",
        f"Тариф, которым скрипт посчитает деньги после прогона: {PRICE_SOURCE}",
        "Запросы, которые в облако не ушли, в счёт API не попадают. Для них скрипт пишет оценку: символы промпта разделить на 2 (как `CHARS_PER_TOKEN_ESTIMATE` в `day28/settings.py`), все токены запроса как промах кэша. Выход берётся из `eval_count` Ollama, если он есть. Оценка помечена отдельно и не выдаётся за счёт.",
    ]


def _catalog_lines() -> list[str]:
    lines = [
        "Двадцать запросов лежат в `questions.py`. Корзина выводится правилом из текста, отдельной команды «пошли в облако» у запроса нет.",
        "",
        "| id | Корзина | О чём |",
        "| --- | --- | --- |",
    ]
    for item in catalog():
        lines.append(f"| `{item['id']}` | {BUCKET_TITLE.get(item['bucket'], item['bucket'])} | {item['title']} |")
    return lines


def render_pending(payload: dict[str, Any] | None = None) -> str:
    note = ""
    if isinstance(payload, dict) and payload.get("note"):
        note = str(payload["note"])
    lines = [
        "# День 30. Гибрид: локально и облако",
        "",
        "Приложение само выбирает локальную Ollama или облачный `deepseek-flash`. Выбор делает код в `policy.py`.",
        "",
        "## Живой прогон",
        "",
        note or "Живой прогон ещё не выполнен. Доли, стоимости и объёма данных здесь нет.",
        "",
        "Числа с этой машины в отчёт не подставляются. Их запишет `check_hybrid.py` на Windows-ПК автора в `runs.json` и заново соберёт этот файл.",
        "",
        "Видео тоже снимается там: на странице должен быть виден режим, простой запрос, личный запрос и кнопка офлайна. Пока прогона не было, ролика в репозитории нет.",
        "",
        "## Правило переключения",
        "",
        *_rule_lines(),
        "",
        "## Запросы",
        "",
        *_catalog_lines(),
        "",
        "## Команды на Windows",
        "",
        "Из каталога `day30`. Нужны Ollama с `qwen2.5:3b`, ключ `DEEPSEEK_API_KEY` в `day02/.env` и пакеты индекса дня 21.",
        "",
        "```",
        "python -m pip install -r ../day21/requirements.txt",
        "python -m unittest test_day30.py",
        "python check_key.py",
        "python app.py",
        "python check_hybrid.py",
        "python check_offline.py",
        "```",
        "",
        "Страница: `http://127.0.0.1:8770`. Офлайн на странице: кнопка «Включить офлайн». Скрипт `check_offline.py` включает тот же флаг и проверяет сеть по закрытому адресу `127.0.0.1:9`. Результат пишет в `offline-runs.json` и `offline-report.md`.",
        "",
        "`check_hybrid.py` не трогает `runs.json`, если Ollama не отвечает, модели нет, ключа нет или до `api.deepseek.com` не достучаться. В этом случае онлайн-отчёт не подменяется.",
        "",
        "Один локальный вызов на запрос, без повторов формата как в дне 28. Если проверка не прошла и правило разрешает облако, второй вызов уже облачный.",
        "",
    ]
    return "\n".join(lines)


def render_offline_pending(payload: dict[str, Any] | None = None) -> str:
    note = ""
    if isinstance(payload, dict) and payload.get("note"):
        note = str(payload["note"])
    lines = [
        "# День 30. Офлайн",
        "",
        note or "Офлайн-сценарий ещё не выполнен. Что увидел пользователь, здесь не придумано.",
        "",
        "Скрипт `check_offline.py` включает флаг офлайна и проверяет сеть по адресу `127.0.0.1:9`, куда соединение не проходит. Клиент DeepSeek при этом не создаётся. Четыре запроса: простой `s03-add`, сложный `c02-three`, длинный `l01-needle`, личный `p01-person`. В файл попадёт текст режима и текст рядом с ответом, то есть то, что страница показывает пользователю.",
        "",
        "Пока этого прогона нет, ни режима, ни ответов здесь нет.",
        "",
    ]
    return "\n".join(lines)


def _fit(value: Any) -> str:
    if value is True:
        return "да"
    if value is False:
        return "нет"
    return "нет данных"


def render(payload: dict[str, Any]) -> str:
    if payload.get("status") != "ok":
        return render_pending(payload)
    summary = payload.get("summary") or {}
    rows = payload.get("rows") or []
    lines = [
        "# День 30. Гибрид: локально и облако",
        "",
        "Числа ниже сняты скриптом `check_hybrid.py` и лежат в `runs.json`.",
        "",
        f"- Когда: {payload.get('started_at') or 'время не записано'}.",
        f"- Ollama: {payload.get('ollama_version') or 'версия не записана'}. Модель: {payload.get('model') or 'не записана'}.",
        f"- Облако: {payload.get('cloud_model') or 'deepseek-flash'}.",
        "",
        "## Правило переключения",
        "",
        *_rule_lines(),
        "",
        "## Итог прогона",
        "",
        f"- Запросов: {summary.get('total')}.",
        f"- Только локально (в облако не уходили): {summary.get('local_only')}.",
        f"- Ушли в облако: {summary.get('cloud')}. Из них сразу в облако: {summary.get('cloud_direct')}. Сначала локально, потом облако: {summary.get('escalated')}.",
        f"- Данные не покинули устройство: {summary.get('stayed_requests')} запросов, {summary.get('stayed_chars')} символов промпта, {summary.get('stayed_bytes')} байт UTF-8.",
        f"- Реальный счёт облака: {money(summary.get('actual_usd'))}.",
        f"- Оценка, если бы локальные запросы тоже ушли в облако: {money(summary.get('estimate_usd'))}.",
        f"- Сколько стоило бы отправить всё в облако (реальный счёт плюс эта оценка): {money(summary.get('all_cloud_usd'))}.",
        f"- Оценка экономии на запросах, которые остались локально: {money(summary.get('savings_usd'))}.",
        "",
        "Экономия равна оценке, а не отдельному счёту: запросы, которые не уходили в облако, DeepSeek не тарифицировал. Приватные запросы в облако ради этой оценки не отправлялись.",
        "",
        f"Тариф: {summary.get('price_source') or PRICE_SOURCE}",
        "",
        "## По запросам",
        "",
        "| id | Корзина | План | Куда ушло | Проверка | В облако | Символов не ушло |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| `{id}` | {bucket} | {plan} | {used} | {check} | {cloud} | {chars} |".format(
                id=row.get("id"),
                bucket=BUCKET_TITLE.get(row.get("bucket"), row.get("bucket")),
                plan=row.get("plan"),
                used=row.get("used"),
                check=_fit(row.get("verify_ok")),
                cloud=_fit(row.get("cloud_called")),
                chars=row.get("stayed_chars"),
            )
        )
    lines.extend(["", "## Что показал ответ", ""])
    for row in rows:
        visible = row.get("user_visible") or {}
        preview = str(row.get("answer") or "").replace("\n", " ")
        if len(preview) > 180:
            preview = preview[:177] + "..."
        errors = "; ".join(row.get("verify_errors") or [])
        lines.append(f"### {row.get('id')}")
        lines.append("")
        lines.append(f"- Режим: {visible.get('mode')}. {visible.get('notice')}")
        lines.append(f"- Куда ушло: {visible.get('where')}. {visible.get('check')}.")
        if errors:
            lines.append(f"- Ошибки проверки: {errors}.")
        if row.get("cloud_cost_usd") is not None:
            lines.append(f"- Счёт этого облачного вызова: {money(row.get('cloud_cost_usd'))}.")
        if row.get("estimate_cost_usd") is not None:
            measured = "выход взят из eval_count" if row.get("estimate_output_measured") else "выход в оценку не вошёл"
            lines.append(f"- Оценка облака для этого локального запроса: {money(row.get('estimate_cost_usd'))} ({measured}).")
        lines.append(f"- Ответ: {preview or 'пусто'}.")
        lines.append("")
    return "\n".join(lines)


def render_offline(payload: dict[str, Any]) -> str:
    if payload.get("status") != "ok":
        return render_offline_pending(payload)
    lines = [
        "# День 30. Офлайн",
        "",
        "Прогон `check_offline.py`. Облако для этого процесса выключено флагом, адрес провайдера в проверке сети закрыт.",
        "",
        f"- Когда: {payload.get('started_at') or 'время не записано'}.",
        f"- Ollama: {payload.get('ollama_version') or 'версия не записана'}. Модель: {payload.get('model') or 'не записана'}.",
        f"- Флаг офлайна: {payload.get('offline_flag')}. Адрес облака доступен: {payload.get('cloud_reachable')}.",
        f"- Вызовов облака: {payload.get('cloud_calls')}.",
        "",
        "Текст режима, который видит пользователь:",
        "",
        payload.get("mode_label") or "текст режима не записан",
        "",
        "## Запросы",
        "",
    ]
    for row in payload.get("rows") or []:
        visible = row.get("user_visible") or {}
        lines.append(f"### {row.get('id')}")
        lines.append("")
        lines.append(f"- Режим на экране: {visible.get('mode_text') or visible.get('mode')}")
        lines.append(f"- Подпись маршрута: {visible.get('route')}")
        lines.append(f"- Куда ушло: {visible.get('where')}. {visible.get('check')}.")
        lines.append(f"- Текст рядом с ответом: {visible.get('notice')}")
        lines.append(f"- Локальная модель вызвана: {row.get('local_called')}. Облако вызвано: {row.get('cloud_called')}.")
        lines.append("")
    if payload.get("cloud_calls"):
        lines.append("Офлайн-проверка не сошлась: облако всё же было вызвано.")
        lines.append("")
    else:
        lines.append("Облако в этом сценарии не вызывалось. Пользователь остался на локальной модели, и текст режима это говорит.")
        lines.append("")
    return "\n".join(lines)


def write_report(payload: dict[str, Any]) -> None:
    REPORT_PATH.write_text(render(payload), encoding="utf-8")


def write_offline_report(payload: dict[str, Any]) -> None:
    OFFLINE_REPORT_PATH.write_text(render_offline(payload), encoding="utf-8")


def ensure_pending_files() -> None:
    if not RUNS_PATH.exists():
        import json

        RUNS_PATH.write_text(json.dumps(pending_runs(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not REPORT_PATH.exists():
        REPORT_PATH.write_text(render_pending(pending_runs()), encoding="utf-8")
    if not OFFLINE_RUNS_PATH.exists():
        import json

        OFFLINE_RUNS_PATH.write_text(json.dumps(pending_offline(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not OFFLINE_REPORT_PATH.exists():
        OFFLINE_REPORT_PATH.write_text(render_offline_pending(pending_offline()), encoding="utf-8")
