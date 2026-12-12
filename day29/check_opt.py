"""Живой прогон дня 29. Без Ollama числа не пишет и прошлый runs.json не затирает.

Из каталога day29:

    python check_opt.py
    python check_opt.py --variant prompt-norefuse
    python check_opt.py --report-only
    python check_opt.py --list
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import paths  # noqa: F401
from bridge import load_day28
from report import REPORT_PATH, RUNS_PATH, pending_runs, render
from runner import (
    collect_retrieval,
    make_local_agent,
    merge_payload,
    retrieval_block,
    run_matrix,
    stored_retrieval,
    unload_all,
    write_json,
)
from settings import EXPECTED_HOST, VARIANTS, default_variants, variant_by_id

DEFAULT_TIMEOUT = 900.0


def _stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Сравнение локальных моделей для RAG дня 28")
    parser.add_argument("--variant", action="append", default=[], help="id варианта, можно повторять")
    parser.add_argument("--list", action="store_true", help="показать варианты и выйти")
    parser.add_argument("--report-only", action="store_true", help="пересобрать report.md из runs.json")
    parser.add_argument("--refresh-search", action="store_true", help="заново найти чанки, не брать их из runs.json")
    parser.add_argument("--host", default="", help="адрес Ollama, иначе OLLAMA_HOST или 127.0.0.1:11434")
    parser.add_argument("--timeout", type=float, default=None, help="таймаут одного запроса, секунды")
    parser.add_argument("--runs", default="", help="путь к runs.json")
    parser.add_argument("--report-out", default="", help="путь к report.md")
    return parser.parse_args(argv)


def _runs_path(args: argparse.Namespace) -> Path:
    return Path(args.runs) if args.runs else RUNS_PATH


def _report_path(args: argparse.Namespace) -> Path:
    return Path(args.report_out) if args.report_out else REPORT_PATH


def _print_list() -> None:
    print("Полный прогон:", flush=True)
    for item in default_variants():
        pull = "скачать" if item["pull"] else "уже стоит"
        print(
            f"  {item['id']}: {item['model']}, {item['quant']}, окно {item['num_ctx']}, "
            f"шаблон {item['template']}, {pull}",
            flush=True,
        )
    print("Только по флагу --variant:", flush=True)
    for item in VARIANTS:
        if item["default"]:
            continue
        print(f"  {item['id']}: {item['model']}, окно {item['num_ctx']}", flush=True)
    print("Скачать:", flush=True)
    for item in VARIANTS:
        if item["pull"]:
            print(f"  ollama pull {item['model']}", flush=True)


def _load_payload(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return pending_runs()
    return json.loads(path.read_text(encoding="utf-8"))


def _save(runs_path: Path, report_path: Path, payload: dict[str, Any]) -> None:
    write_json(runs_path, payload)
    report_path.write_text(render(payload), encoding="utf-8")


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
    measure = load_day28()["bridge"].load_day26()["measure"]
    return any(measure.same_model(name, wanted) for name in names)


def _missing_message(variant: dict[str, Any], names: list[str]) -> str:
    shown = ", ".join(names[:30]) if names else "список пуст"
    return (
        f"В Ollama нет модели {variant['model']}. "
        f"Скачайте: ollama pull {variant['model']}. Сейчас есть: {shown}."
    )


def _rss_reader() -> Any:
    measure = load_day28()["bridge"].load_day26()["measure"]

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
    measure = load_day28()["bridge"].load_day26()["measure"]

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
    search = load_day28()["bridge"].load_search()
    try:
        index = search.load_index(index_name)
    except FileNotFoundError as error:
        raise SystemExit(str(error)) from error
    except ImportError as error:
        raise SystemExit(
            "Не хватает пакета индекса дня 21 "
            f"({error}). Установите: python -m pip install -r ../day21/requirements.txt"
        ) from error
    embedder = search.load_embedder()
    return search.open_retriever(strategy=index_name, mode=mode, index=index, embedder=embedder)


def _now() -> str:
    return load_day28()["bridge"].load_core()["clock"].now_moscow()


def _control_specs() -> list[dict[str, Any]]:
    controls, _traps = load_day28()["score"].questions()
    return list(controls)


def _wanted(ids: list[str]) -> tuple[list[dict[str, Any]], str]:
    if not ids:
        return [dict(item) for item in default_variants()], ""
    wanted = []
    for vid in ids:
        item = variant_by_id(vid)
        if item is None:
            known = ", ".join(row["id"] for row in VARIANTS)
            return [], f"Неизвестный вариант {vid}. Известные: {known}."
        wanted.append(dict(item))
    return wanted, ""


def run_live(args: argparse.Namespace) -> int:
    wanted, error = _wanted(args.variant)
    if error:
        print(error, flush=True)
        return 2
    day28 = load_day28()
    measure = day28["bridge"].load_day26()["measure"]
    client_cls = day28["bridge"].load_day26()["client"].OllamaClient
    host = measure.normalize_host(args.host or os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434")
    transport = client_cls(host)
    ok, detail = day28["ollama"].ollama_reachable(transport)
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
        print(
            f"Ollama на {host} не отдала список моделей ({tag_error}). Живой прогон не записан.",
            flush=True,
        )
        return 2
    available = []
    missing = []
    for item in wanted:
        if _installed(names, item["model"]):
            available.append(item)
        else:
            missing.append(item)
            print(_missing_message(item, names), flush=True)
    if not available:
        print("Ни один выбранный тег не найден. Числа в отчёт не записаны.", flush=True)
        return 2

    runs_path = _runs_path(args)
    report_path = _report_path(args)
    previous = _load_payload(runs_path) if runs_path.is_file() else pending_runs()
    specs = _control_specs()
    settings28 = day28["settings"]
    index_name = settings28.DEFAULT_INDEX
    mode = settings28.DEFAULT_MODE
    questions = None if args.refresh_search else stored_retrieval(previous, specs)
    if questions is None:
        print(f"Поиск: индекс {index_name}, режим {mode}, переформулировка выключена.", flush=True)
        try:
            retriever = _open_search(index_name, mode)
        except SystemExit as error:
            message = error.code if isinstance(error.code, str) else "Индекс не открылся."
            print(message, flush=True)
            print("Живой прогон не записан.", flush=True)
            return 2
        agent = make_local_agent(_SilentChat(), retriever)
        questions = collect_retrieval(agent, specs)
    else:
        print("Поиск взят из runs.json, чанки те же.", flush=True)
    block = retrieval_block(questions, index_name=index_name, mode=mode)
    timeout = args.timeout
    if timeout is None:
        raw = (os.environ.get("OLLAMA_TIMEOUT") or "").strip()
        try:
            timeout = float(raw) if raw else DEFAULT_TIMEOUT
        except ValueError:
            timeout = DEFAULT_TIMEOUT

    from chat import MeasuringChat

    rss = _rss_reader()
    available_mem = _available_reader()

    def make_chat(variant: dict[str, Any]) -> Any:
        def read_ps() -> dict[str, Any] | None:
            status, body = transport.ps()
            if status != 200 or not isinstance(body, dict):
                return None
            return {
                "size": measure.ps_size_for(body, variant["model"]),
                "context_length": measure.ps_context_length(body, variant["model"]),
            }

        return MeasuringChat(
            variant["model"],
            host=host,
            num_ctx=int(variant["num_ctx"]),
            timeout=timeout,
            transport=transport,
            read_rss=rss,
            read_available=available_mem,
            read_ps=read_ps,
        )

    def unload() -> str:
        return unload_all(transport)

    records = run_matrix(available, specs, questions, make_chat=make_chat, unload=unload, log=print)
    for item in missing:
        skipped = dict(item)
        skipped["skip"] = True
        skipped["skip_reason"] = _missing_message(item, names)
        records.extend(
            run_matrix([skipped], specs, questions, make_chat=make_chat, unload=lambda: "", log=None)
        )
    hardware = measure.collect_hardware()
    meta = {
        "finished_at": _now(),
        "ollama_version": detail,
        "ollama_host": host,
        "hardware": hardware,
        "expected_host": EXPECTED_HOST,
        "index": index_name,
        "mode": mode,
        "rewrite": False,
        "cloud": False,
        "timeout_sec": timeout,
        "ttft_method": "stream",
    }
    payload = merge_payload(previous, records, block, meta)
    _save(runs_path, report_path, payload)
    ok_count = sum(1 for row in records if row.get("status") == "ok")
    print(f"Записаны {runs_path.name} и {report_path.name}. Успешных вариантов: {ok_count}.", flush=True)
    if ok_count == 0:
        return 2
    return 0


class _SilentChat:
    """Заглушка на время поиска: переформулировка выключена, complete вызываться не должен."""

    backend = "ollama"
    model = ""
    num_ctx = 4096

    def complete(self, *_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Переформулировка в дне 29 выключена, модель на поиске не вызывается")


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
