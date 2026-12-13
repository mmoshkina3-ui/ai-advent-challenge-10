"""Живой прогон 20 запросов. Пишет runs.json и report.md только если Ollama и облако доступны.

Из каталога day30:
    python check_hybrid.py
    python check_hybrid.py --report-only

Без Ollama, без модели, без ключа или без сети до api.deepseek.com файл результатов не трогается.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from typing import Any

import paths  # noqa: F401
from clients import CloudClient, LocalClient, cloud_reachable, env_host, env_model, env_num_ctx, load_cloud_key, model_ready
from cost import summarize_rows
from hybrid import HybridEngine
from paths import RUNS_PATH
from questions import catalog
from report import pending_runs, write_report
from settings import CLOUD_MODEL


def _stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="20 запросов гибрида, онлайн")
    parser.add_argument("--report-only", action="store_true", help="собрать report.md из текущего runs.json")
    parser.add_argument("--model", default="", help="имя модели Ollama, иначе OLLAMA_MODEL или qwen2.5:3b")
    return parser.parse_args(argv)


def _load_runs() -> dict[str, Any]:
    if not RUNS_PATH.exists():
        return pending_runs()
    return json.loads(RUNS_PATH.read_text(encoding="utf-8"))


def _open_search() -> Any:
    from retrieve import fetch_hits, open_retriever

    tool = open_retriever()

    def _get(question: str) -> list[dict[str, Any]]:
        return fetch_hits(tool, question)

    return _get


def main(argv: list[str] | None = None) -> None:
    _stdout()
    args = parse_args(argv)
    if args.report_only:
        payload = _load_runs()
        write_report(payload)
        print(f"Отчёт пересобран: {paths.REPORT_PATH}")
        if payload.get("status") != "ok":
            print("В runs.json нет живого прогона, числа в отчёт не добавлялись.")
        return

    host = env_host()
    model = args.model.strip() or env_model()
    ready, detail = model_ready(host, model)
    if not ready:
        raise SystemExit(detail + " runs.json не изменён.")
    secret = load_cloud_key()
    if not secret:
        raise SystemExit("Нет DEEPSEEK_API_KEY в day02/.env или day30/.env. runs.json не изменён.")
    if not cloud_reachable():
        raise SystemExit(
            "До api.deepseek.com не достучаться. Онлайн-отчёт не записан. "
            "Для режима без облака: python check_offline.py"
        )
    try:
        retriever = _open_search()
    except Exception as error:  # noqa: BLE001
        raise SystemExit(f"Поиск по корпусу не открылся: {error}. runs.json не изменён.") from error

    engine = HybridEngine(
        LocalClient(model, host=host, num_ctx=env_num_ctx()),
        CloudClient(secret),
        network_up=True,
        key_loaded=True,
        retriever=retriever,
        secret=secret,
    )
    rows: list[dict[str, Any]] = []
    for spec in catalog():
        print(f"{spec['id']} ...", flush=True)
        row = engine.run(spec)
        rows.append(row)
        where = "облако" if row["cloud_called"] else "локально"
        print(f"  {where}, проверка {'да' if row['verify_ok'] else 'нет'}", flush=True)
    summary = summarize_rows(rows)
    payload = {
        "status": "ok",
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "ollama_version": detail,
        "model": model,
        "host": host,
        "cloud_model": CLOUD_MODEL,
        "summary": summary,
        "rows": rows,
        "note": "Живой онлайн-прогон 20 запросов.",
    }
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(payload)
    print(
        "Только локально: {local_only} из {total}. В облако: {cloud}. "
        "Не ушло с устройства: {stayed_requests} запросов, {stayed_bytes} байт.".format(**summary)
    )
    print(f"Записано: {RUNS_PATH}")


if __name__ == "__main__":
    main()
