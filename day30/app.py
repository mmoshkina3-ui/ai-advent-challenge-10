"""Страница гибрида. Браузер говорит только с этим процессом, ключ облака в страницу не входит.

Запуск из каталога day30:
    python app.py
Страница: http://127.0.0.1:8770
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable

import paths  # noqa: F401
from clients import CloudClient, LocalClient, cloud_reachable, env_host, env_model, env_num_ctx, load_cloud_key, scrub
from guard import leak_in_json, leak_places
from hybrid import HybridEngine, public_json
from policy import banner
from questions import catalog
from settings import APP_HOST, APP_PORT, CLOUD_MODEL, CLOUD_URL

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>День 30. Локально и облако</title>
  <style>
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; font: 16px/1.45 "Segoe UI", sans-serif; background: #f3f0e8; color: #1d1a16; }
    header, main { width: min(820px, calc(100% - 24px)); margin: 0 auto; }
    header { padding: 20px 0 8px; }
    h1 { margin: 0 0 8px; font-size: 1.45rem; }
    #mode { margin: 0 0 10px; padding: 12px 14px; border-radius: 12px; font-weight: 650; }
    #mode[data-mode="online"] { background: #d7ead7; }
    #mode[data-mode="offline"] { background: #f3d48a; }
    #mode[data-mode="unknown"] { background: #e7e0d4; }
    .note { margin: 0 0 8px; color: #4d463d; }
    form { display: grid; gap: 8px; }
    textarea, select { width: 100%; font: inherit; border: 1px solid #cfc6b8; border-radius: 8px; padding: 8px; }
    textarea { min-height: 110px; }
    .row { display: flex; flex-wrap: wrap; gap: 8px; }
    button { font: inherit; padding: 8px 14px; border: 0; border-radius: 8px; background: #2d6a4f; color: white; cursor: pointer; }
    button.quiet { background: #6b645b; }
    button:disabled { opacity: 0.55; cursor: default; }
    article { margin: 12px 0; padding: 12px; background: white; border-radius: 12px; }
    .meta { color: #4d463d; font-size: 0.92rem; margin-bottom: 6px; }
    .notice { margin: 6px 0; }
    p { white-space: pre-wrap; margin: 0; }
  </style>
</head>
<body>
  <header>
    <h1>День 30. Локально и облако</h1>
    <div id="mode" data-mode="unknown" role="status">Режим уточняется: страница спрашивает сервер, онлайн сейчас или офлайн.</div>
    <p id="keyline" class="note">Ключ облака остаётся на сервере. В эту страницу он не подставляется.</p>
    <p id="extra" class="note"></p>
  </header>
  <main>
    <form id="ask">
      <label>Готовый запрос
        <select id="sample"><option value="">Свой текст</option></select>
      </label>
      <textarea id="prompt" placeholder="Напишите вопрос. Простой пойдёт в локальную модель. Личные данные с устройства не уйдут."></textarea>
      <div class="row">
        <button id="send" type="submit">Спросить</button>
        <button id="offline" class="quiet" type="button">Включить офлайн</button>
      </div>
    </form>
    <div id="log"></div>
  </main>
  <script>
    const modeEl = document.querySelector("#mode");
    const keyEl = document.querySelector("#keyline");
    const extraEl = document.querySelector("#extra");
    const sampleEl = document.querySelector("#sample");
    const promptEl = document.querySelector("#prompt");
    const offlineEl = document.querySelector("#offline");
    const logEl = document.querySelector("#log");
    const samples = new Map();

    function paint(status) {
      modeEl.dataset.mode = status.mode || "unknown";
      modeEl.textContent = status.mode_label || "Режим не пришёл от сервера.";
      keyEl.textContent = status.cloud_key_loaded
        ? "Ключ облака загружен на сервере и в браузер не передаётся."
        : "Ключ облака на сервере не найден. Облако вызываться не будет.";
      const bits = [];
      bits.push("Локальная модель: " + (status.local_model || "не названа"));
      bits.push("Облако: " + (status.cloud_model || "не названо"));
      if (status.corpus_note) bits.push(status.corpus_note);
      extraEl.textContent = bits.join(". ") + ".";
      offlineEl.textContent = status.offline_flag ? "Вернуть сеть" : "Включить офлайн";
    }

    async function refresh() {
      const response = await fetch("/api/status");
      paint(await response.json());
    }

    async function loadSamples() {
      const response = await fetch("/api/questions");
      const data = await response.json();
      for (const item of data.questions || []) {
        samples.set(item.id, item.text);
        const option = document.createElement("option");
        option.value = item.id;
        option.textContent = item.bucket_label + ": " + item.title;
        sampleEl.append(option);
      }
    }

    sampleEl.addEventListener("change", () => {
      const text = samples.get(sampleEl.value);
      if (text) promptEl.value = text;
    });

    offlineEl.addEventListener("click", async () => {
      const status = await (await fetch("/api/status")).json();
      await fetch("/api/mode", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({offline: !status.offline_flag})
      });
      await refresh();
    });

    document.querySelector("#ask").addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = promptEl.value.trim();
      if (!text) return;
      const send = document.querySelector("#send");
      send.disabled = true;
      try {
        const response = await fetch("/api/ask", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({question: text})
        });
        const data = await response.json();
        const article = document.createElement("article");
        const meta = document.createElement("div");
        meta.className = "meta";
        const visible = data.user_visible || {};
        meta.textContent = (visible.where || "") + ". " + (visible.check || "");
        const route = document.createElement("div");
        route.className = "meta";
        route.textContent = visible.route || "";
        const notice = document.createElement("div");
        notice.className = "notice";
        notice.textContent = visible.notice || data.error || "Ответ не пришёл.";
        const answer = document.createElement("p");
        answer.textContent = visible.answer || "";
        article.append(meta, route, notice, answer);
        logEl.prepend(article);
      } catch (error) {
        const article = document.createElement("article");
        article.textContent = "Запрос к локальному серверу не прошёл.";
        logEl.prepend(article);
      } finally {
        send.disabled = false;
        await refresh();
      }
    });

    refresh();
    loadSamples();
  </script>
</body>
</html>
"""

BUCKET_LABEL = {
    "simple": "простой",
    "complex": "сложный",
    "long": "длинный",
    "private": "личный",
}


class AppState:
    def __init__(
        self,
        engine: HybridEngine,
        secret: str,
        *,
        probe: Callable[[], bool],
        offline_flag: bool = False,
        local_model: str = "",
        corpus_note: str = "",
    ) -> None:
        self.engine = engine
        self.secret = secret
        self.probe = probe
        self.offline_flag = offline_flag
        self.local_model = local_model
        self.corpus_note = corpus_note
        self.lock = threading.Lock()

    def reachability(self) -> bool:
        try:
            return bool(self.probe())
        except Exception:
            return False

    def apply_network(self) -> bool:
        online = not self.offline_flag and self.reachability()
        self.engine.network_up = online
        self.engine.key_loaded = bool(self.secret)
        return online

    def status(self) -> dict[str, Any]:
        reachable = self.reachability()
        online = not self.offline_flag and reachable and bool(self.secret)
        self.engine.network_up = not self.offline_flag and reachable
        self.engine.key_loaded = bool(self.secret)
        return {
            "mode": "online" if online else "offline",
            "mode_label": banner(network_up=not self.offline_flag and reachable, key_loaded=bool(self.secret)),
            "offline_flag": self.offline_flag,
            "cloud_reachable": reachable,
            "cloud_key_loaded": bool(self.secret),
            "local_model": self.local_model,
            "cloud_model": CLOUD_MODEL,
            "corpus_note": self.corpus_note,
        }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _state(self) -> AppState:
        return self.server.state  # type: ignore[attr-defined]

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, payload: dict[str, Any]) -> None:
        secret = self._state().secret
        if leak_in_json(payload, secret) and secret:
            payload = json.loads(scrub(json.dumps(payload, ensure_ascii=False), secret))
        raw = public_json(payload, secret).encode("utf-8")
        self._send(code, raw, "application/json; charset=utf-8")

    def do_GET(self) -> None:
        path = self._path()
        if path == "/":
            page = PAGE.encode("utf-8")
            self._send(200, page, "text/html; charset=utf-8")
            return
        state = self._state()
        if path == "/api/status":
            self._json(200, state.status())
            return
        if path == "/api/questions":
            items = []
            for spec in catalog():
                items.append(
                    {
                        "id": spec["id"],
                        "title": spec["title"],
                        "bucket": spec["bucket"],
                        "bucket_label": BUCKET_LABEL.get(spec["bucket"], spec["bucket"]),
                        "text": spec["text"],
                    }
                )
            self._json(200, {"questions": items})
            return
        self._json(404, {"error": "нет такой страницы"})

    def _read(self) -> tuple[dict[str, Any] | None, str]:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return None, "Тело запроса не JSON"
        if length > 500_000:
            return None, "Слишком длинный запрос"
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}, ""
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, "Тело запроса не JSON"
        if not isinstance(payload, dict):
            return None, "Тело запроса не JSON"
        return payload, ""

    def do_POST(self) -> None:
        state = self._state()
        path = self._path()
        payload, error = self._read()
        if error or payload is None:
            self._json(400, {"error": error or "Тело запроса не JSON"})
            return
        if path == "/api/mode":
            state.offline_flag = bool(payload.get("offline"))
            self._json(200, state.status())
            return
        if path == "/api/ask":
            question = str(payload.get("question") or payload.get("text") or "").strip()
            if not question:
                self._json(400, {"error": "Пустой вопрос"})
                return
            with state.lock:
                state.apply_network()
                result = state.engine.ask_text(question)
            visible = result.get("user_visible") or {}
            self._json(
                200,
                {
                    "id": result.get("id"),
                    "plan": result.get("plan"),
                    "reason": result.get("reason"),
                    "local_called": result.get("local_called"),
                    "cloud_called": result.get("cloud_called"),
                    "verify_ok": result.get("verify_ok"),
                    "stayed_chars": result.get("stayed_chars"),
                    "stayed_bytes": result.get("stayed_bytes"),
                    "user_visible": visible,
                },
            )
            return
        self._json(404, {"error": "нет такого запроса"})


def make_server(state: AppState, port: int = 0) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((APP_HOST, port), Handler)
    httpd.state = state  # type: ignore[attr-defined]
    return httpd


def serve_in_thread(state: AppState, port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    httpd = make_server(state, port)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    host, bound = httpd.server_address[:2]
    return httpd, f"http://{host}:{bound}"


def try_retriever() -> tuple[Callable[[str], list[dict[str, Any]]] | None, str]:
    try:
        from retrieve import fetch_hits, open_retriever

        tool = open_retriever()

        def _get(question: str) -> list[dict[str, Any]]:
            return fetch_hits(tool, question)

        return _get, ""
    except Exception as error:  # noqa: BLE001 - страница живёт и без индекса
        return None, f"Поиск по корпусу не открылся: {error}"


def build_state(
    *,
    secret: str,
    offline_flag: bool = False,
    probe: Callable[[], bool] | None = None,
    local: Any = None,
    cloud: Any = None,
    retriever: Callable[[str], list[dict[str, Any]]] | None = None,
    corpus_note: str = "",
    local_model: str = "",
) -> AppState:
    model = local_model or env_model()
    engine = HybridEngine(
        local if local is not None else LocalClient(model, host=env_host(), num_ctx=env_num_ctx()),
        cloud if cloud is not None else (CloudClient(secret) if secret else None),
        network_up=not offline_flag,
        key_loaded=bool(secret),
        retriever=retriever,
        secret=secret,
    )
    return AppState(
        engine,
        secret,
        probe=probe or cloud_reachable,
        offline_flag=offline_flag,
        local_model=model,
        corpus_note=corpus_note,
    )


def page_leak(secret: str) -> list[str]:
    return leak_places(PAGE, secret)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    secret = load_cloud_key()
    retriever, corpus_note = try_retriever()
    if not corpus_note:
        corpus_note = "Поиск по корпусу дня 21 включён."
    state = build_state(secret=secret, retriever=retriever, corpus_note=corpus_note)
    httpd = make_server(state, APP_PORT)
    print(f"Страница: http://{APP_HOST}:{APP_PORT}")
    print("Ключ в браузер не отдаётся. Остановить сервер: Ctrl+C.")
    if not secret:
        print("DEEPSEEK_API_KEY не найден. Облако вызываться не будет, локальная модель останется.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("Остановлено.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    os.chdir(paths.ROOT)
    main()
