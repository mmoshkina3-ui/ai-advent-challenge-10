"""Офлайн-сценарий. Облако не вызывается: флаг офлайна и закрытый адрес.

Из каталога day30, когда Ollama уже запущена:
    python check_offline.py

Пишет offline-runs.json и offline-report.md. Если Ollama не отвечает, файлы не трогает.
Ключ, если он есть, остаётся в процессе страницы. Клиент DeepSeek не создаётся.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime

import paths  # noqa: F401
from app import build_state, serve_in_thread
from clients import Generation, LocalClient, cloud_reachable, env_host, env_model, env_num_ctx, load_cloud_key, model_ready
from paths import OFFLINE_RUNS_PATH
from questions import offline_catalog
from report import pending_offline, write_offline_report

# Локальный ответ на длинном журнале может занять несколько минут.
LOCAL_TIMEOUT_GUARD = 400


def _stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


class ClosedCloud:
    """Заглушка вместо DeepSeek. Если её всё же вызвали, в сеть она не ходит."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages: list[dict[str, str]]) -> Generation:
        self.calls += 1
        return Generation(
            content="",
            backend="deepseek",
            error="офлайн-сценарий не отправляет запрос в облако",
            sent=True,
        )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Офлайн-сценарий дня 30")
    parser.add_argument("--report-only", action="store_true")
    parser.add_argument("--model", default="")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    _stdout()
    args = parse_args(argv)
    if args.report_only:
        payload = pending_offline()
        if OFFLINE_RUNS_PATH.exists():
            payload = json.loads(OFFLINE_RUNS_PATH.read_text(encoding="utf-8"))
        write_offline_report(payload)
        print(f"Офлайн-отчёт пересобран: {paths.OFFLINE_REPORT_PATH}")
        return

    host = env_host()
    model = args.model.strip() or env_model()
    ready, detail = model_ready(host, model)
    if not ready:
        raise SystemExit(detail + " offline-runs.json не изменён.")

    cloud = ClosedCloud()
    # Ключ может лежать в памяти, чтобы плашка показала, что он на сервере.
    # Клиент облака его не получает. Сеть проверяется по закрытому порту, не по DeepSeek.
    secret = load_cloud_key()

    def probe() -> bool:
        return cloud_reachable("127.0.0.1", 9, timeout=0.4)

    state = build_state(
        secret=secret,
        offline_flag=True,
        probe=probe,
        local=LocalClient(model, host=host, num_ctx=env_num_ctx()),
        cloud=cloud,
        retriever=None,
        corpus_note="Офлайн-сценарий. Облако выключено.",
        local_model=model,
    )
    # Корпусные вопросы офлайн-набора, которым нужен поиск: c02. Подключаем поиск, если он открывается.
    try:
        from retrieve import fetch_hits, open_retriever

        tool = open_retriever()
        state.engine.retriever = lambda question: fetch_hits(tool, question)
        state.corpus_note = "Офлайн-сценарий. Облако выключено. Поиск по корпусу локальный."
    except Exception as error:  # noqa: BLE001
        print(f"Поиск не открылся, сложный вопрос пойдёт без фрагментов: {error}")

    httpd, base = serve_in_thread(state, 0)
    try:
        page = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        status = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read().decode("utf-8"))
        rows = []
        for spec in offline_catalog():
            print(f"{spec['id']} ...", flush=True)
            request = urllib.request.Request(
                base + "/api/ask",
                data=json.dumps({"question": spec["text"]}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=LOCAL_TIMEOUT_GUARD) as response:
                body = json.loads(response.read().decode("utf-8"))
            rows.append(
                {
                    "id": spec["id"],
                    "title": spec["title"],
                    "bucket": spec["bucket"],
                    "local_called": body.get("local_called"),
                    "cloud_called": body.get("cloud_called"),
                    "verify_ok": body.get("verify_ok"),
                    "plan": body.get("plan"),
                    "user_visible": body.get("user_visible") or {},
                }
            )
            notice = (body.get("user_visible") or {}).get("notice") or ""
            print(f"  {notice}", flush=True)
    finally:
        httpd.shutdown()
        httpd.server_close()

    payload = {
        "status": "ok",
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "ollama_version": detail,
        "model": model,
        "offline_flag": status.get("offline_flag"),
        "cloud_reachable": status.get("cloud_reachable"),
        "mode_label": status.get("mode_label"),
        "html_mentions_offline": "офлайн" in page.lower(),
        "cloud_calls": cloud.calls,
        "rows": rows,
        "note": "Офлайн-сценарий. Ответы и подписи такие, какие страница отдала клиенту.",
    }
    OFFLINE_RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_offline_report(payload)
    print(f"Записано: {OFFLINE_RUNS_PATH}")
    if cloud.calls:
        print("Облачная заглушка была вызвана. В отчёте это отмечено. В DeepSeek запрос не уходил.")


if __name__ == "__main__":
    main()
