"""Живой прогон дня 26: локальная Ollama, несколько моделей и лестница контекста.

python bench.py
python bench.py --report-only

Модели нужно скачать заранее (`ollama pull ...`). Скрипт их не выдумывает и сам не качает:
время скачивания не должно попасть в замер генерации.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from client import OllamaClient
from measure import (
    SLOW_WALL_SECONDS,
    MemorySampler,
    collect_hardware,
    context_boundary,
    context_honor,
    looks_like_memory_error,
    matching_pids,
    model_disk_size,
    model_size_boundary,
    normalize_host,
    parse_meminfo,
    parse_ollama_verbose,
    parse_vmstat_balloon,
    prompt_record,
    ps_context_length,
    ps_size_for,
    ps_vram_size,
    same_model,
    show_summary,
    sum_rss,
    windows_mem_available,
    windows_ollama_rss,
)
from prompts import NEEDLE, PROMPTS, build_long_prompt, chars_for_tokens, needle_hit
from report import render_report

ROOT = Path(__file__).resolve().parent
RUNS_PATH = ROOT / "runs.json"
REPORT_PATH = ROOT / "report.md"
PROC = Path("/proc")

PLAN = (
    {"name": "qwen2.5:0.5b", "role": "small"},
    {"name": "qwen2.5:3b", "role": "medium"},
    {"name": "qwen2.5:7b", "role": "large"},
    {"name": "qwen2.5:14b", "role": "huge"},
)

LADDERS = {
    "small": (512, 4096, 8192, 16384, 32768, 65536, 131072, 262144, 1048576),
    "medium": (8192, 32768, 131072),
    "large": (8192, 32768, 65536),
    "huge": (),
}

try:
    MOSCOW = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:
    MOSCOW = timezone(timedelta(hours=3))


def now_iso() -> str:
    return datetime.now(MOSCOW).isoformat(timespec="seconds")


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Замеры локальной модели, день 26")
    parser.add_argument("--report-only", action="store_true", help="Собрать report.md из уже записанного runs.json")
    parser.add_argument("--extend", action="store_true", help="Дописать лестницу 14B и попытку qwen2.5:32b в существующий runs.json")
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    parser.add_argument("--runs", type=Path, default=RUNS_PATH)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args(argv)
    if args.report_only:
        runs = json.loads(args.runs.read_text(encoding="utf-8"))
        args.report.write_text(render_report(runs), encoding="utf-8")
        print(f"Отчёт пересобран: {args.report}")
        return
    if args.extend:
        runs = extend_runs(normalize_host(args.host), args.runs)
        save(runs, args.runs, args.report)
        print(f"Дописано: {args.runs} и {args.report}")
        return
    runs = execute(normalize_host(args.host))
    save(runs, args.runs, args.report)
    print(f"Готово: {args.runs} и {args.report}")


def extend_runs(host: str, runs_path: Path) -> dict:
    """Дописывает в уже снятый прогон лестницу 14B и попытку модели 32B."""
    runs = json.loads(runs_path.read_text(encoding="utf-8"))
    client = OllamaClient(host)
    code, _version = client.version()
    if code != 200:
        raise SystemExit("Ollama не отвечает на " + host)

    def checkpoint() -> None:
        runs["limits"] = _limits(runs["models"])
        save(runs, runs_path, REPORT_PATH)

    fourteen = next((item for item in runs["models"] if item.get("name") == "qwen2.5:14b"), None)
    if fourteen is not None and fourteen.get("loaded"):
        _continue_ladder(client, fourteen, (8192, 32768), checkpoint)
    else:
        print("14B не была успешно загружена, лестницу не продолжаю", flush=True)

    name = "qwen2.5:32b"
    extra = next((item for item in runs["models"] if item.get("name") == name), None)
    missing = extra is not None and "не найдена" in (extra.get("error") or "")
    if extra is None or missing:
        if extra is None:
            extra = {
                "name": name,
                "role": "too_big",
                "attempted": True,
                "loaded": False,
                "disk_size_bytes": None,
                "parameter_size": "",
                "quantization": "",
                "family": "",
                "format": "",
                "context_length": None,
                "error": "",
                "runs": [],
            }
            runs["models"].append(extra)
        else:
            extra["runs"] = []
            extra["error"] = ""
            extra["loaded"] = False
        checkpoint()
        run_model(client, extra, runs, checkpoint)
    runs["finished_at"] = now_iso()
    runs["limits"] = _limits(runs["models"])
    return runs


def _continue_ladder(client: OllamaClient, record: dict, contexts: tuple[int, ...], checkpoint) -> None:
    have = {run.get("id") for run in record.get("runs") or []}
    seen = [run for run in record.get("runs") or [] if run.get("ladder") and str(run.get("id") or "").startswith("ctx-") and "fill" not in str(run.get("id"))]
    for num_ctx in contexts:
        run_id = f"ctx-{num_ctx}"
        if run_id in have:
            continue
        if context_boundary(seen) is not None:
            print(f"лестница 14B уже упёрлась, шаг {num_ctx} не запускаю", flush=True)
            break
        run = _raw_run(
            client,
            record,
            run_id=run_id,
            prompt=PROMPTS[0]["text"],
            prompt_id="short",
            num_ctx=num_ctx,
            num_predict=16,
            timeout=SLOW_WALL_SECONDS + 60,
            unload=False,
            note="короткий запрос, растёт только num_ctx",
            ladder=True,
            checkpoint=checkpoint,
        )
        seen.append(run)
        if context_boundary(seen) is not None:
            print(f"лестница 14B остановлена на num_ctx {num_ctx}", flush=True)
            break


def execute(host: str) -> dict:
    client = OllamaClient(host)
    code, version_body = client.version()
    if code != 200:
        raise SystemExit(
            "Ollama не отвечает на "
            + host
            + ". Запусти `ollama serve` и повтори. Ответ: "
            + json.dumps(version_body, ensure_ascii=False)
        )
    runs: dict = {
        "day": 26,
        "started_at": now_iso(),
        "finished_at": None,
        "stack": {
            "name": "ollama",
            "version": version_body.get("version") or "",
            "host": host,
            "cli_version": _cli_version(),
        },
        "hardware": collect_hardware(),
        "prompts": [dict(item) for item in PROMPTS],
        "cli": None,
        "models": [],
        "limits": None,
    }
    def checkpoint() -> None:
        runs["limits"] = _limits(runs["models"])
        save(runs, RUNS_PATH, REPORT_PATH)

    for spec in PLAN:
        record = {
            "name": spec["name"],
            "role": spec["role"],
            "attempted": True,
            "loaded": False,
            "disk_size_bytes": None,
            "parameter_size": "",
            "quantization": "",
            "family": "",
            "format": "",
            "context_length": None,
            "error": "",
            "runs": [],
        }
        runs["models"].append(record)
        checkpoint()
        run_model(client, record, runs, checkpoint)
        checkpoint()
    runs["finished_at"] = now_iso()
    runs["limits"] = _limits(runs["models"])
    return runs


def run_model(client: OllamaClient, record: dict, runs: dict, checkpoint) -> None:
    name = record["name"]
    role = record["role"]
    print(f"\n== {name} ({role}) ==", flush=True)
    disk, summary = inspect_model(client, name)
    record["disk_size_bytes"] = disk
    record["parameter_size"] = summary.get("parameter_size") or ""
    record["quantization"] = summary.get("quantization") or ""
    record["family"] = summary.get("family") or ""
    record["format"] = summary.get("format") or ""
    record["context_length"] = summary.get("context_length")
    if disk is None:
        record["error"] = f"модель не найдена локально. Сначала: ollama pull {name}"
        print(record["error"], flush=True)
        return

    if role == "small":
        unload_model(client, name)
        runs["cli"] = run_cli(name, PROMPTS[0]["text"], timeout=180)
        print(
            f"cli: {runs['cli'].get('status')} { _short(runs['cli'].get('answer') or runs['cli'].get('error') or '') }",
            flush=True,
        )
        unload_model(client, name)

    _prompt_run(client, record, "short-cold", "short", num_ctx=2048, num_predict=24, timeout=_timeout(role, 180), unload=True, note="короткий запрос, модель перед этим выгружена", checkpoint=checkpoint)
    if not _ok(record) and looks_like_memory_error(_first_error(record)):
        unload_all(client)
        record["memory_pressure"] = press_memory()
        checkpoint()
        _prompt_run(
            client,
            record,
            "short-retry",
            "short",
            num_ctx=2048,
            num_predict=24,
            timeout=_timeout(role, 180),
            unload=True,
            note="повтор короткого запроса после попытки сдуть balloon гипервизора",
            checkpoint=checkpoint,
        )
    if not _ok(record):
        record["error"] = _first_error(record)
        record["loaded"] = False
        return
    record["loaded"] = True
    _prompt_run(client, record, "short-warm", "short", num_ctx=2048, num_predict=24, timeout=_timeout(role, 180), unload=False, note="тот же короткий запрос, модель уже в памяти", checkpoint=checkpoint)
    if role not in {"huge", "too_big"}:
        predict = 160 if role == "small" else (100 if role == "medium" else 64)
        _prompt_run(client, record, "reason", "reason", num_ctx=2048, num_predict=predict, timeout=_timeout(role, 240), unload=False, note="рассуждение", checkpoint=checkpoint)
    if role in {"small", "medium"}:
        predict = 280 if role == "small" else 80
        _prompt_run(
            client,
            record,
            "long-gen",
            "long-gen",
            num_ctx=2048,
            num_predict=predict,
            timeout=_timeout(role, 300),
            unload=False,
            note="длинная генерация",
            checkpoint=checkpoint,
        )
        long_text = build_long_prompt(chars_for_tokens(700))
        _raw_run(
            client,
            record,
            run_id="long-prompt",
            prompt=long_text,
            prompt_id="long-prompt",
            num_ctx=2048,
            num_predict=16,
            timeout=180,
            unload=False,
            note="длинный вход, цель около 700 токенов, num_ctx 2048",
            ladder=False,
            checkpoint=checkpoint,
        )
    _ladder(client, record, role, checkpoint)
    if role == "small" and _short_ctx_ok(record, 8192):
        fill_tokens = min(6000, int(8192 * 0.6))
        _raw_run(
            client,
            record,
            run_id="ctx-fill-8192",
            prompt=build_long_prompt(chars_for_tokens(fill_tokens)),
            prompt_id="long-prompt",
            num_ctx=8192,
            num_predict=16,
            timeout=SLOW_WALL_SECONDS + 30,
            unload=False,
            note=f"длинный вход, цель около {fill_tokens} токенов, num_ctx 8192",
            ladder=True,
            checkpoint=checkpoint,
        )
    record["loaded"] = any(run.get("status") == "ok" for run in record["runs"])
    record["error"] = "" if record["loaded"] else _first_error(record)


def _ladder(client: OllamaClient, record: dict, role: str, checkpoint) -> None:
    if not record["loaded"]:
        return
    seen: list[dict] = []
    for num_ctx in LADDERS.get(role, ()):
        run = _raw_run(
            client,
            record,
            run_id=f"ctx-{num_ctx}",
            prompt=PROMPTS[0]["text"],
            prompt_id="short",
            num_ctx=num_ctx,
            num_predict=16,
            timeout=SLOW_WALL_SECONDS + 30,
            unload=False,
            note="короткий запрос, растёт только num_ctx",
            ladder=True,
            checkpoint=checkpoint,
        )
        seen.append(run)
        if context_boundary(seen) is not None:
            print(f"лестница остановлена на num_ctx {num_ctx}", flush=True)
            break


def _prompt_run(client, record, run_id, prompt_id, *, num_ctx, num_predict, timeout, unload, note, checkpoint) -> dict:
    text = next(item["text"] for item in PROMPTS if item["id"] == prompt_id)
    return _raw_run(
        client,
        record,
        run_id=run_id,
        prompt=text,
        prompt_id=prompt_id,
        num_ctx=num_ctx,
        num_predict=num_predict,
        timeout=timeout,
        unload=unload,
        note=note,
        ladder=False,
        checkpoint=checkpoint,
    )


def _raw_run(
    client: OllamaClient,
    record: dict,
    *,
    run_id: str,
    prompt: str,
    prompt_id: str,
    num_ctx: int,
    num_predict: int,
    timeout: float,
    unload: bool,
    note: str,
    ladder: bool,
    checkpoint=None,
) -> dict:
    name = record["name"]
    if unload:
        unload_model(client, name)
    placeholder = {
        "id": run_id,
        "model": name,
        "status": "running",
        "note": note,
        "ladder": ladder,
        "num_ctx": num_ctx,
        "num_predict": num_predict,
        "error": "",
    }
    record["runs"].append(placeholder)
    if checkpoint is not None:
        checkpoint()
    print(f"start {name} {run_id} ctx={num_ctx} predict={num_predict}", flush=True)
    available_before = _mem_available()
    sampler = MemorySampler(_rss_bytes, _mem_available, interval=0.25).start()
    try:
        parsed = client.generate(
            name,
            prompt,
            num_ctx=num_ctx,
            num_predict=num_predict,
            timeout=timeout,
        )
    finally:
        memory = sampler.stop()
    ps_code, ps_body = client.ps()
    ps_size = ps_size_for(ps_body, name) if ps_code == 200 else None
    ps_vram = ps_vram_size(ps_body, name) if ps_code == 200 else None
    realized = ps_context_length(ps_body, name) if ps_code == 200 else None
    honored, context_note = context_honor(
        num_ctx,
        realized,
        record.get("context_length") if isinstance(record.get("context_length"), int) else None,
        parsed.get("load_seconds"),
        parsed.get("wall_seconds"),
    )
    answer = parsed.get("answer") or ""
    run = {
        "id": run_id,
        "model": name,
        "prompt_id": prompt_id,
        "prompt": prompt_record(prompt),
        "note": note,
        "ladder": ladder,
        "num_ctx": num_ctx,
        "num_predict": num_predict,
        "temperature": 0,
        "seed": 1,
        "status": parsed.get("status"),
        "error": parsed.get("error") or "",
        "http_status": parsed.get("http_status"),
        "answer": answer,
        "done_reason": parsed.get("done_reason") or "",
        "eval_count": parsed.get("eval_count"),
        "eval_duration_ns": parsed.get("eval_duration_ns"),
        "eval_tokens_per_second": parsed.get("eval_tokens_per_second"),
        "prompt_eval_count": parsed.get("prompt_eval_count"),
        "prompt_eval_duration_ns": parsed.get("prompt_eval_duration_ns"),
        "prompt_tokens_per_second": parsed.get("prompt_tokens_per_second"),
        "load_duration_ns": parsed.get("load_duration_ns"),
        "load_seconds": parsed.get("load_seconds"),
        "total_duration_ns": parsed.get("total_duration_ns"),
        "total_seconds": parsed.get("total_seconds"),
        "wall_seconds": parsed.get("wall_seconds"),
        "peak_rss_bytes": memory.get("peak_rss_bytes"),
        "rss_samples": memory.get("samples"),
        "mem_available_before_bytes": available_before,
        "mem_available_min_bytes": memory.get("mem_available_min_bytes"),
        "ollama_ps_size_bytes": ps_size,
        "ollama_ps_vram_bytes": ps_vram,
        "realized_num_ctx": realized,
        "context_honored": honored,
        "context_note": context_note,
        "disk_size_bytes": record.get("disk_size_bytes"),
        "needle_hit": needle_hit(answer) if NEEDLE in prompt else None,
    }
    record["runs"][-1] = run
    if checkpoint is not None:
        checkpoint()
    print(
        f"done {run_id}: {run['status']} load={_fmt(run.get('load_seconds'))}s "
        f"eval={_fmt(run.get('eval_tokens_per_second'))} tok/s "
        f"prompt={_fmt(run.get('prompt_tokens_per_second'))} tok/s "
        f"wall={_fmt(run.get('wall_seconds'))}s "
        f"rss={run.get('peak_rss_bytes')} "
        f"err={_short(run.get('error') or '')}",
        flush=True,
    )
    return run


def inspect_model(client: OllamaClient, name: str) -> tuple[int | None, dict]:
    code, tags = client.tags()
    entry = None
    if code == 200:
        for item in tags.get("models") or []:
            if isinstance(item, dict) and same_model(str(item.get("name") or ""), name):
                entry = item
                break
    size = None if entry is None else entry.get("size")
    disk = size if isinstance(size, int) else None
    summary = {"parameter_size": "", "quantization": "", "family": "", "format": "", "context_length": None}
    if disk is None:
        return None, summary
    show_code, body = client.show(name)
    if show_code == 200:
        summary = show_summary(body)
    details = entry.get("details") or {}
    if isinstance(details, dict):
        if not summary.get("parameter_size"):
            summary["parameter_size"] = details.get("parameter_size") or ""
        if not summary.get("quantization"):
            summary["quantization"] = details.get("quantization_level") or ""
        if not summary.get("family"):
            summary["family"] = details.get("family") or ""
        if not summary.get("format"):
            summary["format"] = details.get("format") or ""
        if summary.get("context_length") is None and isinstance(details.get("context_length"), int):
            summary["context_length"] = details.get("context_length")
    return disk, summary


def press_memory(
    target_bytes: int = 6 * 1024 ** 3,
    step_bytes: int = 128 * 1024 ** 1024,
    hold_seconds: float = 5.0,
    pause_after: float = 1.0,
) -> dict:
    """Занять и отпустить анонимную память, чтобы balloon гипервизора мог сжаться.

    Это не оценка. В ответ кладутся доступная память и balloon до, в момент удержания и после.
    """
    before = _mem_available()
    balloon_before = _balloon()
    chunks: list[bytearray] = []
    allocated = 0
    error = ""
    try:
        while allocated + step_bytes <= target_bytes:
            available = _mem_available() or 0
            if available < step_bytes + 800 * 1024 * 1024:
                break
            buf = bytearray(step_bytes)
            for offset in range(0, step_bytes, 4096):
                buf[offset] = 1
            chunks.append(buf)
            allocated += step_bytes
    except MemoryError as exc:
        error = f"MemoryError: {exc}"
    if hold_seconds > 0 and chunks:
        time.sleep(hold_seconds)
    held = _mem_available()
    balloon_held = _balloon()
    chunks.clear()
    gc.collect()
    if pause_after > 0:
        time.sleep(pause_after)
    return {
        "target_bytes": target_bytes,
        "allocated_bytes": allocated,
        "error": error,
        "mem_available_before_bytes": before,
        "mem_available_held_bytes": held,
        "mem_available_after_bytes": _mem_available(),
        "balloon_before": balloon_before,
        "balloon_held": balloon_held,
        "balloon_after": _balloon(),
    }


def unload_all(client: OllamaClient) -> None:
    code, body = client.ps()
    if code != 200:
        return
    for item in body.get("models") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "")
        if name:
            unload_model(client, name)


def unload_model(client: OllamaClient, name: str) -> None:
    client.unload(name)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        code, body = client.ps()
        if code != 200:
            return
        loaded = [str(item.get("name") or "") for item in body.get("models") or [] if isinstance(item, dict)]
        if not any(same_model(item, name) for item in loaded):
            return
        time.sleep(0.3)


def run_cli(model: str, prompt: str, timeout: float) -> dict:
    command = ["ollama", "run", model, prompt, "--verbose"]
    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as error:
        stderr = _as_text(error.stderr)
        stdout = _as_text(error.stdout).strip()
        return {
            "status": "timeout",
            "command": command,
            "exit_code": None,
            "answer": stdout,
            "stderr": stderr[-2000:],
            "verbose": parse_ollama_verbose(stderr),
            "wall_seconds": time.perf_counter() - started,
            "error": f"timeout after {timeout}s",
        }
    except FileNotFoundError:
        return {
            "status": "error",
            "command": command,
            "exit_code": None,
            "answer": "",
            "stderr": "",
            "verbose": {},
            "wall_seconds": 0.0,
            "error": "ollama не найден в PATH",
        }
    stderr = completed.stderr or ""
    stdout = (completed.stdout or "").strip()
    status = "ok" if completed.returncode == 0 and stdout else "error"
    return {
        "status": status,
        "command": command,
        "exit_code": completed.returncode,
        "answer": stdout,
        "stderr": stderr[-2000:],
        "verbose": parse_ollama_verbose(stderr),
        "wall_seconds": time.perf_counter() - started,
        "error": "" if status == "ok" else (stderr.strip()[-500:] or f"код {completed.returncode}"),
    }


def save(runs: dict, runs_path: Path, report_path: Path) -> None:
    runs_path.write_text(json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path.write_text(render_report(runs), encoding="utf-8")


def _limits(models: list[dict]) -> dict:
    contexts = {}
    for model in models:
        ladder_rows = [run for run in model.get("runs") or [] if run.get("ladder")]
        contexts[model.get("name") or ""] = context_boundary(ladder_rows)
    return {"context": contexts, "models": model_size_boundary(models)}


def _rss_bytes() -> int:
    if os.name == "nt":
        return windows_ollama_rss()
    return sum_rss(PROC, matching_pids(PROC))


def _balloon() -> dict | None:
    try:
        text = (PROC / "vmstat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return parse_vmstat_balloon(text)


def _mem_available() -> int | None:
    if os.name == "nt":
        return windows_mem_available()
    try:
        text = (PROC / "meminfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return parse_meminfo(text)["mem_available_bytes"]


def _timeout(role: str, base: float) -> float:
    if role == "huge":
        return max(base, 300)
    if role == "large":
        return max(base, 300)
    if role == "medium":
        return max(base, 240)
    return base


def _ok(record: dict) -> bool:
    return bool(record["runs"]) and record["runs"][-1].get("status") == "ok"


def _first_error(record: dict) -> str:
    for run in record.get("runs") or []:
        if run.get("status") != "ok" and run.get("error"):
            return str(run["error"])
    for run in record.get("runs") or []:
        if run.get("status") not in {"ok", "running"}:
            return str(run.get("status") or "ошибка")
    return ""


def _short_ctx_ok(record: dict, num_ctx: int) -> bool:
    for run in record.get("runs") or []:
        if run.get("id") == f"ctx-{num_ctx}" and run.get("status") == "ok":
            wall = run.get("wall_seconds") or 0
            return wall < SLOW_WALL_SECONDS
    return False


def _cli_version() -> str:
    try:
        completed = subprocess.run(
            ["ollama", "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (completed.stdout or completed.stderr or "").strip()


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _fmt(value) -> str:
    if not isinstance(value, (int, float)):
        return "н/д"
    return f"{value:.2f}"


def _short(text: str, limit: int = 120) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 3] + "..."


if __name__ == "__main__":
    main()
