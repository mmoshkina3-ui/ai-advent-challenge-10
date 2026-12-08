"""Короткий живой прогон чата в runs.json и report.md.

Числа попадают в файл только если их прислала Ollama или их замерили эти часы.
Если сервер модели не запущен, режим будет dry: без ток/с и без выдуманных таймингов.

Запуск из папки day27: python record.py
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import threading
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import http.client

from app import configure, make_server, parse_sse_chunk
from client import DEFAULT_HOST, DEFAULT_MODEL, OllamaClient, assert_local_ollama

HERE = Path(__file__).resolve().parent
SHORT_PROMPT = "Столица Франции? Ответь одним словом."
LONG_PROMPT = "Считай вслух от 1 до 40. Каждое число с новой строки. Без пояснений."
SECOND_PROMPT = "Назови один цвет одним словом."
CANCEL_PROMPT = "Перечисли дни недели, каждый с новой строки."
MISSING_MODEL = "day27-no-such-model"
CLOSED_PORT = "http://127.0.0.1:9"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_machine() -> dict:
    """Только то, что удалось прочитать у этой машины. Чужие замеры сюда не копируются."""
    info: dict = {"os": platform.platform(), "kernel": platform.release()}
    count = os.cpu_count()
    if count:
        info["cpu_count"] = count
    cpu = _cpu_model()
    if cpu:
        info["cpu_model"] = cpu
    memory = _meminfo()
    info.update(memory)
    return info


def _cpu_model() -> str:
    name = _cpu_from_cpuinfo(_read_text("/proc/cpuinfo"))
    if name:
        return name
    if platform.system() == "Windows":
        return _windows_cpu_name()
    return ""


def _cpu_from_cpuinfo(text: str) -> str:
    for line in (text or "").splitlines():
        if line.lower().startswith("model name"):
            return line.split(":", 1)[1].strip()
    return ""


def _windows_cpu_name(run=None) -> str:
    """Сначала Cim (имя вроде Ultra 5 125H), затем wmic Name=, затем processor()."""
    runner = run or _run_capture
    cim = _cpu_from_cim(
        runner(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance -ClassName Win32_Processor | Select-Object -First 1 -ExpandProperty Name)",
            ]
        )
    )
    if cim:
        return cim
    wmic = _cpu_from_wmic(runner(["wmic", "cpu", "get", "Name", "/value"]))
    if wmic:
        return wmic
    return platform.processor() or ""


def _cpu_from_cim(text: str) -> str:
    for line in (text or "").splitlines():
        name = line.strip()
        if not name or name.lower() in ("name", "name="):
            continue
        if name.lower().startswith("name="):
            return name.split("=", 1)[1].strip()
        return name
    return ""


def _cpu_from_wmic(text: str) -> str:
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("Name="):
            return stripped.split("=", 1)[1].strip()
    return ""


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _run_capture(command: list[str]) -> str:
    import subprocess

    try:
        raw = subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    if isinstance(raw, str):
        return raw
    return _decode_command(raw)


def _decode_command(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw[:80]:
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _meminfo() -> dict:
    found = _mem_from_meminfo(_read_text("/proc/meminfo"))
    if found:
        return found
    if platform.system() == "Windows":
        return _windows_memory()
    return {}


def _mem_from_meminfo(text: str) -> dict:
    found: dict = {}
    for line in (text or "").splitlines():
        if line.startswith("MemTotal:"):
            found["mem_total_bytes"] = int(line.split()[1]) * 1024
        elif line.startswith("MemAvailable:"):
            found["mem_available_bytes"] = int(line.split()[1]) * 1024
    return found


def _windows_memory() -> dict:
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return {}
        return {
            "mem_total_bytes": int(status.ullTotalPhys),
            "mem_available_bytes": int(status.ullAvailPhys),
        }
    except (AttributeError, OSError, ValueError):
        return {}


def _conn(port: int, timeout: float) -> http.client.HTTPConnection:
    return http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)


def get_json(port: int, path: str, timeout: float = 15) -> tuple[int, dict]:
    conn = _conn(port, timeout)
    try:
        conn.request("GET", path, headers={"Connection": "close"})
        response = conn.getresponse()
        raw = response.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"error": raw.strip() or "ответ не JSON"}
        if not isinstance(body, dict):
            body = {"error": raw.strip() or "ответ не объект"}
        return response.status, body
    finally:
        conn.close()


def post_json(port: int, path: str, payload: dict | None, timeout: float = 15) -> tuple[int, dict]:
    conn = _conn(port, timeout)
    try:
        data = b"{}" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn.request(
            "POST",
            path,
            body=data,
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        response = conn.getresponse()
        raw = response.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            body = {"error": raw.strip()}
        if not isinstance(body, dict):
            body = {"error": raw.strip()}
        return response.status, body
    finally:
        conn.close()


def read_sse(response: http.client.HTTPResponse, on_event=None) -> list[dict]:
    """read1 отдаёт кусок, не дожидаясь конца ответа."""
    events: list[dict] = []
    buffer = ""

    def take(text: str) -> str:
        parsed, rest = parse_sse_chunk(text)
        for name, data in parsed:
            item = {"event": name, "data": data}
            events.append(item)
            if on_event is not None:
                on_event(item)
        return rest

    while True:
        chunk = response.read1(65536)
        if not chunk:
            break
        buffer = take(buffer + chunk.decode("utf-8", errors="replace"))
    if buffer.strip():
        take(buffer + "\n\n")
    return events


def post_events(port: int, payload: dict, timeout: float, on_event=None) -> tuple[list[dict], float, float | None]:
    started = time.perf_counter()
    first_token: float | None = None

    def observe(item: dict) -> None:
        nonlocal first_token
        if item.get("event") == "token" and first_token is None:
            first_token = time.perf_counter() - started
        if on_event is not None:
            on_event(item)

    conn = _conn(port, timeout)
    try:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn.request(
            "POST",
            "/api/chat",
            body=data,
            headers={"Content-Type": "application/json", "Connection": "close"},
        )
        response = conn.getresponse()
        if response.status != 200:
            raw = response.read().decode("utf-8", errors="replace")
            try:
                body = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                body = {"error": raw.strip() or f"HTTP {response.status}"}
            message = body.get("error") if isinstance(body, dict) else raw
            return [{"event": "error", "data": {"kind": "http_error", "message": str(message)}}], time.perf_counter() - started, None
        events = read_sse(response, observe)
        return events, time.perf_counter() - started, first_token
    finally:
        conn.close()


def start_stream(port: int, payload: dict, timeout: float) -> dict:
    box: dict = {
        "events": [],
        "error": "",
        "finished": threading.Event(),
        "got_token": threading.Event(),
        "wall": None,
        "ttft": None,
    }

    def run() -> None:
        try:
            events, wall, ttft = post_events(port, payload, timeout, on_event=_mark_token(box))
            box["events"] = events
            box["wall"] = wall
            box["ttft"] = ttft
        except Exception as error:
            box["error"] = f"{type(error).__name__}: {error}"
        finally:
            box["finished"].set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    box["thread"] = thread
    return box


def _mark_token(box: dict):
    def observe(item: dict) -> None:
        if item.get("event") == "token":
            box["got_token"].set()

    return observe


def summarize(events: list[dict]) -> dict:
    text: list[str] = []
    phases: list[str] = []
    end = None
    reason = None
    kind = None
    message = None
    metrics = None
    done_reason = None
    for item in events:
        name = item.get("event")
        data = item.get("data") or {}
        if name == "phase" and data.get("phase"):
            phases.append(str(data["phase"]))
        elif name == "token":
            text.append(str(data.get("text") or ""))
        elif name == "done":
            end = "done"
            metrics = data.get("metrics") if isinstance(data.get("metrics"), dict) else {}
            done_reason = data.get("done_reason") or ""
        elif name == "cancelled":
            end = "cancelled"
            reason = data.get("reason") or ""
            message = data.get("message") or ""
        elif name == "error":
            end = "error"
            kind = data.get("kind") or ""
            message = data.get("message") or ""
    return {
        "text": "".join(text)[:4000],
        "end": end,
        "reason": reason,
        "kind": kind,
        "message": message,
        "metrics": metrics,
        "done_reason": done_reason,
        "phases": phases,
        "chunk_count": sum(1 for item in events if item.get("event") == "token"),
    }


def _metric_fields(metrics: dict | None) -> dict:
    if not metrics:
        return {}
    kept = {}
    for key in (
        "load_seconds",
        "total_seconds",
        "eval_count",
        "eval_duration_ns",
        "eval_tokens_per_second",
        "prompt_eval_count",
        "prompt_eval_duration_ns",
        "prompt_tokens_per_second",
        "load_duration_ns",
        "total_duration_ns",
    ):
        value = metrics.get(key)
        if value is not None:
            kept[key] = value
    return kept


def chat_payload(model: str, prompt: str, num_predict: int) -> dict:
    return {
        "model": model,
        "prompt": prompt,
        "messages": [{"role": "user", "content": prompt}],
        "options": {"temperature": 0, "num_predict": num_predict},
    }


def collect(port: int, model: str, *, probe_unreachable: bool = True) -> dict:
    from app import STATE

    host = DEFAULT_HOST
    if STATE is not None:
        host = getattr(STATE.client, "host", DEFAULT_HOST)
    started = now_iso()
    phases: list[dict] = []
    health_phase, health = _health_phase(port, model)
    phases.append(health_phase)
    reachable = bool(health.get("reachable"))
    present = health.get("model_present")
    if reachable and present is not False:
        phases.append(_stream_phase(port, model))
        phases.append(_replace_phase(port, model))
        phases.append(_cancel_button_phase(port, model))
    if reachable:
        phases.append(_missing_model_phase(port))
    if probe_unreachable:
        phases.append(_unreachable_phase())
    stream = next((item for item in phases if item.get("id") == "stream"), None)
    live = bool(stream and stream.get("end") == "done")
    runs = {
        "day": 27,
        "mode": "live" if live else "dry",
        "policy": "cancel_and_replace",
        "host": host,
        "model": model,
        "ollama_version": health.get("version") or None,
        "started_at": started,
        "finished_at": now_iso(),
        "phases": phases,
    }
    if not live:
        if not reachable:
            runs["dry_reason"] = f"Ollama не отвечает на {host}. Живые токены не снимались."
        elif present is False:
            runs["dry_reason"] = f"Модель {model} не найдена в Ollama. Живые токены не снимались."
        else:
            detail = (stream or {}).get("message") or (stream or {}).get("error") or "короткий ответ не дошёл до done"
            runs["dry_reason"] = f"Живой ответ не записан: {detail}"
    return runs


def _health_phase(port: int, model: str) -> tuple[dict, dict]:
    started = time.perf_counter()
    query = urllib.parse.urlencode({"model": model})
    try:
        status, body = get_json(port, "/api/health?" + query, timeout=15)
    except Exception as error:
        wall = round(time.perf_counter() - started, 3)
        phase = {
            "id": "health",
            "ok": False,
            "reachable": False,
            "http_status": 0,
            "kind": "unreachable",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": wall,
        }
        return phase, {"reachable": False}
    wall = round(time.perf_counter() - started, 3)
    phase = {
        "id": "health",
        "ok": status == 200 and bool(body.get("reachable")),
        "reachable": bool(body.get("reachable")),
        "http_status": status,
        "model_present": body.get("model_present"),
        "model_loaded": body.get("model_loaded"),
        "version": body.get("version") or None,
        "kind": body.get("kind"),
        "message": body.get("message"),
        "wall_seconds": wall,
    }
    return phase, body


def _stream_phase(port: int, model: str) -> dict:
    started = time.perf_counter()
    try:
        events, wall, ttft = post_events(port, chat_payload(model, SHORT_PROMPT, 24), timeout=180)
    except Exception as error:
        return {
            "id": "stream",
            "prompt": SHORT_PROMPT,
            "end": "error",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    summary = summarize(events)
    phase = {
        "id": "stream",
        "prompt": SHORT_PROMPT,
        "phases_seen": summary["phases"],
        "chunk_count": summary["chunk_count"],
        "text": summary["text"],
        "end": summary["end"],
        "wall_seconds": round(wall, 3),
    }
    if ttft is not None:
        phase["time_to_first_token_seconds"] = round(ttft, 3)
    if summary["done_reason"]:
        phase["done_reason"] = summary["done_reason"]
    if summary["kind"]:
        phase["kind"] = summary["kind"]
    if summary["message"]:
        phase["message"] = summary["message"]
    phase.update(_metric_fields(summary["metrics"]))
    return phase


def _replace_phase(port: int, model: str) -> dict:
    started = time.perf_counter()
    first = start_stream(port, chat_payload(model, LONG_PROMPT, 200), timeout=180)
    saw = first["got_token"].wait(60)
    try:
        events, wall, ttft = post_events(port, chat_payload(model, SECOND_PROMPT, 16), timeout=180)
    except Exception as error:
        first["finished"].wait(5)
        return {
            "id": "cancel_replace",
            "first_prompt": LONG_PROMPT,
            "second_prompt": SECOND_PROMPT,
            "first_saw_token": saw or first["got_token"].is_set(),
            "second_end": "error",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    first["finished"].wait(30)
    left = summarize(first["events"])
    right = summarize(events)
    phase = {
        "id": "cancel_replace",
        "policy": "cancel_and_replace",
        "first_prompt": LONG_PROMPT,
        "second_prompt": SECOND_PROMPT,
        "first_saw_token": bool(saw or first["got_token"].is_set()),
        "first_end": left["end"],
        "first_reason": left["reason"],
        "first_text": left["text"],
        "second_end": right["end"],
        "second_text": right["text"],
        "second_chunk_count": right["chunk_count"],
        "wall_seconds": round(time.perf_counter() - started, 3),
    }
    if first.get("error"):
        phase["first_error"] = first["error"]
    if right["message"]:
        phase["second_message"] = right["message"]
    if ttft is not None:
        phase["second_time_to_first_token_seconds"] = round(ttft, 3)
    phase["second_wall_seconds"] = round(wall, 3)
    return phase


def _cancel_button_phase(port: int, model: str) -> dict:
    started = time.perf_counter()
    box = start_stream(port, chat_payload(model, CANCEL_PROMPT, 200), timeout=180)
    saw = box["got_token"].wait(60)
    try:
        status, body = post_json(port, "/api/cancel", {}, timeout=10)
    except Exception as error:
        box["finished"].wait(5)
        return {
            "id": "cancel_button",
            "prompt": CANCEL_PROMPT,
            "saw_token": saw or box["got_token"].is_set(),
            "end": "error",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    box["finished"].wait(30)
    summary = summarize(box["events"])
    phase = {
        "id": "cancel_button",
        "prompt": CANCEL_PROMPT,
        "saw_token": bool(saw or box["got_token"].is_set()),
        "cancel_http_status": status,
        "cancel_accepted": bool(body.get("cancelled")),
        "end": summary["end"],
        "reason": summary["reason"],
        "text": summary["text"],
        "wall_seconds": round(time.perf_counter() - started, 3),
    }
    if summary["message"]:
        phase["message"] = summary["message"]
    if box.get("error"):
        phase["error"] = box["error"]
    return phase


def _missing_model_phase(port: int) -> dict:
    started = time.perf_counter()
    try:
        events, wall, _ttft = post_events(port, chat_payload(MISSING_MODEL, "ping", 8), timeout=30)
    except Exception as error:
        return {
            "id": "missing_model",
            "model": MISSING_MODEL,
            "end": "error",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": round(time.perf_counter() - started, 3),
        }
    summary = summarize(events)
    return {
        "id": "missing_model",
        "model": MISSING_MODEL,
        "end": summary["end"],
        "kind": summary["kind"],
        "message": summary["message"],
        "wall_seconds": round(wall, 3),
    }


def _unreachable_phase() -> dict:
    started = time.perf_counter()
    client = OllamaClient(CLOSED_PORT, timeout=2)
    try:
        health = client.health("qwen2.5:0.5b")
    except Exception as error:
        return {
            "id": "unreachable",
            "host": CLOSED_PORT,
            "kind": "unreachable",
            "message": f"{type(error).__name__}: {error}",
            "wall_seconds": round(time.perf_counter() - started, 3),
            "note": "Проверка закрытого локального порта. Облачный API не вызывался, скорость не измерялась.",
        }
    return {
        "id": "unreachable",
        "host": CLOSED_PORT,
        "kind": health.get("kind"),
        "message": health.get("message"),
        "wall_seconds": round(time.perf_counter() - started, 3),
        "note": "Проверка закрытого локального порта. Облачный API не вызывался, скорость не измерялась.",
    }


def _fmt(value, digits: int = 2) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return f"{float(value):.{digits}f}".replace(".", ",")


def _sentence(parts: list[str]) -> str:
    body = " ".join(part for part in parts if part)
    if not body:
        return ""
    if not body.endswith("."):
        body += "."
    return body


def _machine_note(machine: dict) -> str:
    os_name = str((machine or {}).get("os") or "")
    cpu = str((machine or {}).get("cpu_model") or "")
    same_pc = "windows" in os_name.lower() and "Ultra 5 125H" in cpu
    if same_pc:
        return (
            "Это Windows ПК автора адвента (тот же, что в дне 26). "
            "Здесь только поля, которые снял этот прогон; полная таблица железа дня 26 в day26/report.md."
        )
    return "Железо из дня 26 здесь не повторяется: тот замер был на другом компьютере."


def render_report(runs: dict) -> str:
    model = runs.get("model") or DEFAULT_MODEL
    host = runs.get("host") or DEFAULT_HOST
    mode = runs.get("mode") or "dry"
    lines = [
        "# День 27. Локальная модель в веб-чате",
        "",
        "Страница в браузере отправляет реплики только в локальную Ollama и показывает ответ по мере прихода кусков. Облачные LLM не вызываются.",
        "",
        f"Адрес Ollama по умолчанию: `{host}`. Модель по умолчанию: `{model}`.",
        "",
        "## Как запустить",
        "",
        "Нужен свой сервер Ollama и скачанная модель. Ключ не нужен.",
        "",
        "```",
        "ollama serve",
        f"ollama pull {model}",
        "cd day27",
        "python app.py",
        "```",
        "",
        "Страница: http://127.0.0.1:8766",
        "",
        "Переменные, если адрес или модель другие: `OLLAMA_HOST`, `OLLAMA_MODEL`, `PORT`.",
        "",
        "Проверка без живой модели:",
        "",
        "```",
        "cd day27",
        "python -m unittest test_day27.py",
        "```",
        "",
        "Записать короткий прогон в `runs.json` и обновить этот отчёт:",
        "",
        "```",
        "cd day27",
        "python record.py",
        "```",
        "",
        "Если Ollama не запущена, `python record.py` пишет `runs.json` с `mode: dry` и не подставляет скорость.",
        "",
        "## Второй запрос",
        "",
        "Политика: новый запрос отменяет текущую генерацию и сразу начинается сам. Очереди нет.",
        "",
        "Старый ответ в окне помечается как остановленный. В строке статуса на время переключения написано, что предыдущий ответ останавливается.",
        "",
        "Кнопка «Остановить» отменяет текущую генерацию и новую не начинает.",
        "",
        "## Что видно на странице",
        "",
        "- Пока идёт проверка Ollama, статус говорит об этом.",
        "- Если модели нет в памяти, статус говорит, что загрузка может занять несколько секунд. Первый токен приходит только после загрузки.",
        "- Куски ответа дописываются в пузырь сразу, а не одним блоком в конце.",
        "- Ошибка не прячется: нет сервера, нет модели, модель не загрузилась, поток оборвался.",
        "",
        "## Закрытие страницы",
        "",
        "Пока идёт генерация, сервер следит за сокетом браузера. Вкладка закрылась или запрос оборвался: сервер закрывает свой HTTP к Ollama. Генерация не остаётся крутиться без читателя.",
        "",
        "## Этот прогон",
        "",
    ]
    if mode == "dry":
        lines.append(f"Режим прогона: сухой. {runs.get('dry_reason') or 'Живого ответа нет.'}")
        lines.append("")
        lines.append("Скорость генерации не измерялась: модели не дали дописать ответ в этом файле.")
    else:
        version = runs.get("ollama_version") or "версия не пришла"
        lines.append(f"Режим прогона: живой. Ollama {version}, модель `{model}`.")
        lines.append("")
        lines.append("Ниже только поля, которые пришли в этом запуске. Скорость есть лишь если Ollama прислала и число токенов, и длительность.")
    lines.append("")
    when = runs.get("started_at") or ""
    done = runs.get("finished_at") or ""
    if when or done:
        lines.append(f"Время прогона: {when} - {done}.")
        lines.append("")
    machine = runs.get("machine") or {}
    if machine:
        lines.append("Машина, на которой снят этот `runs.json` (это не таблица железа из дня 26):")
        lines.append("")
        for label, key in (
            ("ОС", "os"),
            ("Ядро", "kernel"),
            ("CPU", "cpu_model"),
            ("Ядер", "cpu_count"),
            ("RAM всего, байт", "mem_total_bytes"),
            ("RAM available, байт", "mem_available_bytes"),
        ):
            if machine.get(key) is not None:
                lines.append(f"- {label}: {machine[key]}")
        lines.append("")
    lines.append(_machine_note(machine))
    lines.append("")
    lines.extend(_phase_lines(runs.get("phases") or []))
    lines.extend(
        [
            "",
            "## Тесты",
            "",
            "`python -m unittest test_day27.py` разбирает поток, проверяет отмену и замену, карту ошибок и страницу. Сетевой вызов к настоящей Ollama пропускается, если порт 11434 закрыт.",
            "",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def _phase_lines(phases: list[dict]) -> list[str]:
    lines = ["Фазы:", ""]
    if not phases:
        lines.append("Фаз нет.")
        return lines
    for phase in phases:
        name = phase.get("id") or "фаза"
        if name == "health":
            lines.append(_sentence([
                "Проверка.",
                "Ollama отвечает." if phase.get("ok") else "Ollama не ответила.",
                _wall(phase),
                _present(phase),
            ]))
        elif name == "stream":
            bits = ["Короткий ответ."]
            if phase.get("text"):
                bits.append(f"Текст: «{phase['text']}».")
            if phase.get("chunk_count") is not None:
                bits.append(f"Кусков: {phase['chunk_count']}.")
            ttft = _fmt(phase.get("time_to_first_token_seconds"))
            if ttft:
                bits.append(f"До первого токена: {ttft} с.")
            wall = _fmt(phase.get("wall_seconds"))
            if wall:
                bits.append(f"Всего: {wall} с.")
            load = _fmt(phase.get("load_seconds"))
            if load:
                bits.append(f"Загрузка по полю Ollama: {load} с.")
            if phase.get("eval_count") is not None:
                bits.append(f"Токенов ответа: {phase['eval_count']}.")
            rate = _fmt(phase.get("eval_tokens_per_second"))
            if rate:
                bits.append(f"Скорость: {rate} ток/с.")
            elif phase.get("end") == "done":
                bits.append("Скорость не посчитана: в финальном JSON не было пары eval_count и eval_duration.")
            if phase.get("end") and phase.get("end") != "done":
                bits.append(f"Конец: {phase.get('end')}. {phase.get('message') or ''}")
            seen = phase.get("phases_seen") or []
            if seen:
                bits.append("Статусы страницы: " + ", ".join(str(item) for item in seen) + ".")
            lines.append(_sentence(bits))
        elif name == "cancel_replace":
            lines.append(_sentence([
                "Второй запрос при ещё идущем первом.",
                "Первый запрос увидел токен." if phase.get("first_saw_token") else "Первый запрос токен не успел показать.",
                f"Первый закончился: {phase.get('first_end') or 'неизвестно'}.",
                f"Причина: {phase.get('first_reason')}." if phase.get("first_reason") else "",
                f"Второй закончился: {phase.get('second_end') or 'неизвестно'}.",
                f"Текст второго: «{phase.get('second_text')}»." if phase.get("second_text") else "",
                _wall(phase),
            ]))
        elif name == "cancel_button":
            lines.append(_sentence([
                "Кнопка остановки.",
                "Токен успел прийти." if phase.get("saw_token") else "Токен не пришёл.",
                f"Конец: {phase.get('end') or 'неизвестно'}.",
                f"Причина: {phase.get('reason')}." if phase.get("reason") else "",
                _wall(phase),
            ]))
        elif name == "missing_model":
            lines.append(_sentence([
                f"Несуществующая модель {phase.get('model') or ''}.",
                f"Тип: {phase.get('kind') or phase.get('end') or 'ошибка'}.",
                str(phase.get("message") or ""),
                _wall(phase),
            ]))
        elif name == "unreachable":
            lines.append(_sentence([
                f"Закрытый адрес {phase.get('host') or ''}.",
                f"Тип: {phase.get('kind') or 'ошибка'}.",
                str(phase.get("note") or ""),
                _wall(phase),
            ]))
        else:
            lines.append(_sentence([f"{name}.", str(phase.get("message") or ""), _wall(phase)]))
        lines.append("")
    return lines


def _wall(phase: dict) -> str:
    text = _fmt(phase.get("wall_seconds"))
    if not text:
        return ""
    return f"Время по нашим часам: {text} с."


def _present(phase: dict) -> str:
    present = phase.get("model_present")
    loaded = phase.get("model_loaded")
    bits = []
    if present is True:
        bits.append("Модель есть в списке.")
    elif present is False:
        bits.append("Модели нет в списке.")
    if loaded is True:
        bits.append("Она уже в памяти.")
    elif loaded is False:
        bits.append("В память она ещё не загружена.")
    return " ".join(bits)


def write_outputs(runs: dict, out: Path, report: Path) -> None:
    out.write_text(json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report.write_text(render_report(runs), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Записать короткий прогон локального чата")
    parser.add_argument("--host", default=os.environ.get("OLLAMA_HOST", DEFAULT_HOST))
    parser.add_argument("--model", default=os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL))
    parser.add_argument("--out", type=Path, default=HERE / "runs.json")
    parser.add_argument("--report", type=Path, default=HERE / "report.md")
    parser.add_argument("--skip-unreachable-probe", action="store_true")
    args = parser.parse_args()
    host = assert_local_ollama(args.host)
    configure(OllamaClient(host))
    server = make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    try:
        runs = collect(port, args.model, probe_unreachable=not args.skip_unreachable_probe)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
    runs["machine"] = read_machine()
    runs["finished_at"] = now_iso()
    write_outputs(runs, args.out, args.report)
    print(f"mode={runs['mode']} phases={len(runs['phases'])}")
    print(f"runs={args.out}")
    print(f"report={args.report}")
    if runs.get("dry_reason"):
        print(runs["dry_reason"])


if __name__ == "__main__":
    main()
