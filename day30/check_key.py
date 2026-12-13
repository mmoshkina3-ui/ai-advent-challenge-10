"""Проверка, что ключ облака не попадает в HTML и JSON, которые видит браузер.

Из каталога day30:
    python check_key.py

Живые Ollama и DeepSeek не вызываются. Если в day02/.env есть ключ, проверяется он.
Сам ключ скрипт не печатает.
"""

from __future__ import annotations

import json
import sys
import urllib.request

import paths  # noqa: F401
from app import build_state, page_leak, serve_in_thread
from clients import Generation, load_cloud_key
from guard import leak_in_json, leak_places

SENTINEL = "sk-SENTINEL-DAY30-DO-NOT-LEAK-0001"


class StubLocal:
    def complete(self, messages: list[dict[str, str]]) -> Generation:
        payload = {"answer": "4", "unknown": False, "sources": [], "quotes": []}
        return Generation(
            content=json.dumps(payload, ensure_ascii=False),
            backend="ollama",
            eval_count=2,
            model="stub",
        )


class ClosedCloud:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages: list[dict[str, str]]) -> Generation:
        self.calls += 1
        return Generation(content="", backend="deepseek", error="проверка ключа не ходит в облако", sent=True)


def _stdout() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


def scan(secret: str) -> list[str]:
    """Имена мест, где нашлась секретная строка. Пустой список: клиент чистый."""
    cloud = ClosedCloud()
    state = build_state(
        secret=secret,
        offline_flag=True,
        probe=lambda: False,
        local=StubLocal(),
        cloud=cloud,
        retriever=None,
        corpus_note="Проверка ключа, модели не вызываются.",
        local_model="stub",
    )
    found: list[str] = []
    if page_leak(secret):
        found.append("html-шаблон")
    httpd, base = serve_in_thread(state, 0)
    try:
        page = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
        if leak_places(page, secret):
            found.append("html")
        status = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read().decode("utf-8"))
        if leak_in_json(status, secret):
            found.append("status")
        questions = json.loads(urllib.request.urlopen(base + "/api/questions", timeout=10).read().decode("utf-8"))
        if leak_in_json(questions, secret):
            found.append("questions")
        request = urllib.request.Request(
            base + "/api/ask",
            data=json.dumps({"question": "Сколько будет 2 плюс 2?"}, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        answer = json.loads(urllib.request.urlopen(request, timeout=10).read().decode("utf-8"))
        if leak_in_json(answer, secret):
            found.append("ask")
        if cloud.calls:
            found.append("облако вызвано")
    finally:
        httpd.shutdown()
        httpd.server_close()
    return found


def main() -> None:
    _stdout()
    secret = load_cloud_key() or SENTINEL
    origin = "day02/.env или day30/.env" if load_cloud_key() else "проверочная строка, файла с ключом нет"
    found = scan(secret)
    if found:
        print("Ключ попал в ответ клиенту: " + ", ".join(found) + ". Сам ключ здесь не печатается.")
        raise SystemExit(1)
    print(f"Ключ в HTML и JSON клиенту не попал. Проверялась строка из: {origin}.")


if __name__ == "__main__":
    main()
