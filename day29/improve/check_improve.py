"""Живой прогон способов против отказа. Без Ollama числа не пишет.

Из каталога day29\\improve:

    python check_improve.py
    python check_improve.py --approach plain
    python check_improve.py --report-only
    python check_improve.py --list
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import paths  # noqa: F401
from bridge import core, load_day29
from report import DAY29_RUNS, REPORT_PATH, RUNS_PATH, commands, pending_runs, render
from runner import dumps, merge_payload, resolve_retrieval, run_approaches
from settings import APPROACHES, DEFAULT_MODEL, EXPECTED_HOST, NUM_CTX, approach_by_id, default_approach_ids

DEFAULT_TIMEOUT = 900.0


def _stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Способы получить больше верных ответов локального RAG")
    parser.add_argument("--approach", action="append", default=[], help="id способа, можно повторять")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="тег Ollama, по умолчанию 7b Q3")
    parser.add_argument("--list", action="store_true", help="показать способы и выйти")
    parser.add_argument("--report-only", action="store_true", help="пересобрать report.md из runs.json")
    parser.add_argument("--refresh-search", action="store_true", help="заново найти чанки")
    parser.add_argument("--host", default="", help="адрес Ollama, иначе OLLAMA_HOST или 127.0.0.1:11434")
    parser.add_argument("--timeout", type=float, default=None, help="таймаут одного запроса, секунды")
    parser.add_argument("--runs", default="", help="путь к runs.json этого эксперимента")
    parser.add_argument("--report-out", default="", help="путь к report.md")
    parser.add_argument("--day29-runs", default="", help="откуда взять уже найденные контрольные чанки дня 29")
    return parser.parse_args(argv)


def _runs_path(args: argparse.Namespace) -> Path:
    return Path(args.runs) if args.runs else RUNS_PATH


def _report_path(args: argparse.Namespace) -> Path:
    return Path(args.report_out) if args.report_out else REPORT_PATH


def _day29_path(args: argparse.Namespace) -> Path:
    return Path(args.day29_runs) if args.day29_runs else DAY29_RUNS


def _print_list() -> None:
    print(f"Модель по умолчанию: {DEFAULT_MODEL}, окно {NUM_CTX}", flush=True)
    print("Способы:", flush=True)
    for item in APPROACHES:
        print(f"  {item['id']}: {item['title']}", flush=True)
    print("Команды из каталога day29\\improve:", flush=True)
    for line in commands():
        print(f"  {line}", flush=True)


def _load(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _save(runs_path: Path, report_path: Path, payload: dict[str, Any]) -> None:
    runs_path.write_text(dumps(payload), encoding="utf-8")
    report_path.write_text(render(payload), encoding="utf-8")


def _wanted(ids: list[str]) -> tuple[list[dict[str, Any]], str]:
    if not ids:
        return [dict(item) for item in APPROACHES], ""
    found = []
    for aid in ids:
        item = approach_by_id(aid)
        if item is None:
            known = ", ".join(default_approach_ids())
            return [], f"Неизвестный подход {aid}. Известные: {known}."
        found.append(dict(item))
    return found, ""


def _measure():
    return load_day29()["day28"]["bridge"].load_day26()["measure"]


def _tag_names(transport: Any) -> tuple[list[str], str]:
    status, body = transport.tags()
    if status != 200 or not isinstance(body, dict):
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("error") or "")
        return [], detail or f"HTTP {status}"
    names = []
    for item in body.get("models") or []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            names.append(item["name"])
    return names, ""


def _installed(names: list[str], wanted: str) -> bool:
    measure = _measure()
    return any(measure.same_model(name, wanted) for name in names)


def _rss_reader() -> Any:
    measure = _measure()

    def read() -> int:
        try:
            if os.name == "nt":
                return int(measure.windows_ollama_rss() or 0)
            proc = Path("/proc")
            return int(measure.sum_rss(proc, measure.matching_pids(proc)) or 0)
        except Exception:
            return 0

    return read


def _available_reader() -> Any:
    measure = _measure()

    def read() -> int | None:
        try:
            if os.name == "nt":
                return measure.windows_mem_available()
            text = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
            return measure.parse_meminfo(text).get("mem_available_bytes")
        except Exception:
            return None

    return read


def _open_search(index_name: str, mode: str) -> Any:
    search = load_day29()["day28"]["bridge"].load_search()
    try:
        index = search.load_index(index_name)
    except FileNotFoundError as error:
        raise SystemExit(str(error)) from error
    except ImportError as error:
        raise SystemExit(
            "Не хватает пакета индекса дня 21 "
            f"({error}). Установите: python -m pip install -r ../../day21/requirements.txt"
        ) from error
    embedder = search.load_embedder()
    return search.open_retriever(strategy=index_name, mode=mode, index=index, embedder=embedder)


class _SilentChat:
    """На поиске модель не вызывается: переформулировка выключена."""

    backend = "ollama"
    model = ""
    num_ctx = NUM_CTX

    def complete(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Переформулировка выключена, модель на поиске не вызывается")


def run_live(args: argparse.Namespace) -> int:
    wanted, error = _wanted(args.approach)
    if error:
        print(error, flush=True)
        return 2
    model = (args.model or DEFAULT_MODEL).strip()
    day = load_day29()
    measure = _measure()
    client_cls = day["day28"]["bridge"].load_day26()["client"].OllamaClient
    host = measure.normalize_host(args.host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434")
    transport = client_cls(host)
    ok, detail = day["ollama"].ollama_reachable(transport)
    if not ok:
        print(
            f"Ollama не отвечает на {host}. Живой прогон не записан. "
            "Запустите Ollama и повторите команду. "
            f"Причина: {detail}",
            flush=True,
        )
        return 2
    names, tag_error = _tag_names(transport)
    if tag_error:
        print(f"Ollama на {host} не отдала список моделей ({tag_error}). Живой прогон не записан.", flush=True)
        return 2
    if not _installed(names, model):
        shown = ", ".join(names[:30]) if names else "список пуст"
        print(
            f"В Ollama нет модели {model}. Скачайте: ollama pull {model}. Сейчас есть: {shown}.",
            flush=True,
        )
        print("Числа в отчёт не записаны.", flush=True)
        return 2

    runs_path = _runs_path(args)
    report_path = _report_path(args)
    previous = _load(runs_path) if runs_path.is_file() else pending_runs()
    day29_payload = _load(_day29_path(args))
    controls, traps = day["score"].questions()
    settings28 = day["day28"]["settings"]
    index_name = settings28.DEFAULT_INDEX
    mode = settings28.DEFAULT_MODE

    retriever_box: dict[str, Any] = {}

    def search(specs: list[dict[str, Any]]) -> dict[str, Any]:
        if "retriever" not in retriever_box:
            print(f"Поиск: индекс {index_name}, режим {mode}, переформулировка выключена.", flush=True)
            retriever_box["retriever"] = _open_search(index_name, mode)
        agent = day["runner"].make_local_agent(_SilentChat(), retriever_box["retriever"])
        return day["runner"].collect_retrieval(agent, specs)

    try:
        retrieval = resolve_retrieval(
            previous if previous.get("live_run") else None,
            day29_payload,
            controls,
            traps,
            refresh=bool(args.refresh_search),
            search=search,
            index_name=index_name,
            mode=mode,
        )
    except SystemExit as error:
        message = error.code if isinstance(error.code, str) else "Индекс не открылся."
        print(str(message), flush=True)
        print("Живой прогон не записан.", flush=True)
        return 2
    source = retrieval.get("controls_source")
    if source == "search":
        print("Контрольные чанки найдены заново.", flush=True)
    else:
        print(f"Контрольные чанки взяты из {source}.", flush=True)
    print(f"Ловушки: {retrieval.get('traps_source')}.", flush=True)

    timeout = args.timeout
    if timeout is None:
        raw = (os.environ.get("OLLAMA_TIMEOUT") or "").strip()
        try:
            timeout = float(raw) if raw else DEFAULT_TIMEOUT
        except ValueError:
            timeout = DEFAULT_TIMEOUT

    measuring = day["chat"].MeasuringChat
    rss = _rss_reader()
    available_mem = _available_reader()

    def make_chat(approach: dict[str, Any], tag: str) -> Any:
        del approach

        def read_ps() -> dict[str, Any] | None:
            status, body = transport.ps()
            if status != 200 or not isinstance(body, dict):
                return None
            return {
                "size": measure.ps_size_for(body, tag),
                "context_length": measure.ps_context_length(body, tag),
            }

        return measuring(
            tag,
            host=host,
            num_ctx=NUM_CTX,
            timeout=timeout,
            transport=transport,
            read_rss=rss,
            read_available=available_mem,
            read_ps=read_ps,
        )

    def unload() -> str:
        return day["runner"].unload_all(transport)

    records = run_approaches(
        wanted,
        model,
        controls,
        traps,
        retrieval,
        make_chat=make_chat,
        unload=unload,
        log=print,
    )
    meta = {
        "finished_at": core()["clock"].now_moscow(),
        "ollama_version": detail,
        "ollama_host": host,
        "hardware": measure.collect_hardware(),
        "expected_host": EXPECTED_HOST,
        "index": index_name,
        "mode": mode,
        "rewrite": False,
        "cloud": False,
        "timeout_sec": timeout,
        "num_ctx": NUM_CTX,
        "model": model,
    }
    payload = merge_payload(previous, records, retrieval, meta)
    _save(runs_path, report_path, payload)
    ok_count = sum(1 for row in records if row.get("status") == "ok")
    print(f"Записаны {runs_path.name} и {report_path.name}. Успешных способов: {ok_count}.", flush=True)
    if ok_count == 0:
        return 2
    return 0


def main(argv: list[str] | None = None) -> int:
    _stdout_utf8()
    args = parse_args(argv)
    if args.list:
        _print_list()
        return 0
    if args.report_only:
        runs_path = _runs_path(args)
        report_path = _report_path(args)
        if not runs_path.is_file():
            print("Нет runs.json. Живой прогон не записан.", flush=True)
            return 2
        payload = json.loads(runs_path.read_text(encoding="utf-8"))
        report_path.write_text(render(payload), encoding="utf-8")
        print(f"Отчёт обновлён из {runs_path.name}", flush=True)
        return 0
    return run_live(args)


if __name__ == "__main__":
    sys.exit(main())
