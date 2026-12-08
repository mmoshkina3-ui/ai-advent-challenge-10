"""Чат с локальной моделью.

Запуск: python app.py
Страница: http://127.0.0.1:8766
Модель по умолчанию: qwen2.5:0.5b
Ollama по умолчанию: http://127.0.0.1:11434

Пока ответ печатается, новый запрос останавливает его и начинается сам.
Закрытие страницы рвёт HTTP к Ollama, генерация не остаётся висеть.
"""

from __future__ import annotations

import json
import os
import select
import socket
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from client import (
    DEFAULT_HOST,
    OllamaClient,
    assert_local_ollama,
    default_model,
    map_failure,
)
from session import ChatSession, Generation

PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>День 27. Локальный чат</title>
  <style>
    :root { color-scheme: light; }
    * { box-sizing: border-box; }
    body { margin: 0; font: 16px/1.45 "Segoe UI", sans-serif; background: #f4f1ea; color: #1d1a16; }
    header, main { width: min(760px, calc(100% - 24px)); margin: 0 auto; }
    header { padding: 20px 0 8px; }
    h1 { margin: 0 0 6px; font-size: 1.4rem; }
    .note, .health { margin: 0 0 8px; color: #4d463d; }
    #phase { display: inline-block; margin: 8px 0; padding: 6px 10px; border-radius: 999px; background: #e7e0d4; }
    #phase[data-phase="loading"], #phase[data-phase="checking"], #phase[data-phase="cancelling"] { background: #f3d48a; }
    #phase[data-phase="generating"] { background: #c9dff8; }
    #phase[data-phase="error"] { background: #f3c1b8; }
    #phase[data-phase="done"] { background: #cfe8cf; }
    #error { margin: 8px 0; padding: 10px 12px; background: #f8e4e0; border: 1px solid #e0aaa0; border-radius: 8px; }
    #log { min-height: 240px; max-height: 52vh; overflow: auto; padding: 8px 0 12px; }
    .bubble { margin: 0 0 10px; padding: 10px 12px; border-radius: 12px; background: #fff; }
    .bubble.user { background: #e7f0e4; }
    .who { font-size: 0.78rem; color: #6b645b; margin-bottom: 4px; }
    .bubble p { margin: 0; white-space: pre-wrap; }
    form { display: grid; gap: 8px; padding-bottom: 24px; }
    textarea { width: 100%; min-height: 76px; padding: 8px; font: inherit; border: 1px solid #cfc6b8; border-radius: 8px; }
    .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
    input[type="text"] { font: inherit; padding: 6px 8px; border: 1px solid #cfc6b8; border-radius: 8px; min-width: 180px; }
    button { font: inherit; padding: 8px 14px; border-radius: 8px; border: 0; background: #2d6a4f; color: white; cursor: pointer; }
    button.quiet { background: #6b645b; }
    button:disabled { opacity: 0.55; cursor: default; }
    label { font-size: 0.9rem; }
  </style>
</head>
<body>
  <header>
    <h1>День 27. Чат с локальной моделью</h1>
    <p class="note">Запросы уходят только в Ollama на этой машине. Облачные модели не вызываются.</p>
    <p class="note">Если отправить новый текст, пока ответ ещё идёт, текущая генерация останавливается и начинается новая.</p>
    <p id="health" class="health">Проверяю Ollama.</p>
    <div id="phase" data-phase="idle" role="status">Ожидание.</div>
    <div id="error" role="alert" hidden></div>
  </header>
  <main>
    <div id="log"></div>
    <form id="chat">
      <label>Модель <input id="model" type="text" value="qwen2.5:0.5b" autocomplete="off"></label>
      <textarea id="prompt" placeholder="Напиши сообщение. Enter отправляет, Shift+Enter переносит строку."></textarea>
      <div class="row">
        <button id="send" type="submit">Отправить</button>
        <button id="stop" class="quiet" type="button" disabled>Остановить</button>
      </div>
    </form>
  </main>
  <script>
    const phaseEl = document.querySelector("#phase");
    const errorEl = document.querySelector("#error");
    const healthEl = document.querySelector("#health");
    const logEl = document.querySelector("#log");
    const promptEl = document.querySelector("#prompt");
    const modelEl = document.querySelector("#model");
    const stopEl = document.querySelector("#stop");
    let controller = null;
    let requestSeq = 0;
    let history = [];

    function setPhase(phase, message) {
      phaseEl.dataset.phase = phase;
      phaseEl.textContent = message || phase;
    }
    function showError(text) {
      if (!text) {
        errorEl.hidden = true;
        errorEl.textContent = "";
        return;
      }
      errorEl.hidden = false;
      errorEl.textContent = text;
    }
    function syncStop() {
      stopEl.disabled = !controller;
    }
    function addBubble(role, text) {
      const article = document.createElement("article");
      article.className = "bubble " + role;
      const who = document.createElement("div");
      who.className = "who";
      who.textContent = role === "user" ? "Вы" : "Модель";
      const body = document.createElement("p");
      body.textContent = text;
      article.append(who, body);
      logEl.append(article);
      logEl.scrollTop = logEl.scrollHeight;
      return body;
    }
    function modelName() {
      return modelEl.value.trim() || "qwen2.5:0.5b";
    }
    async function refreshHealth() {
      try {
        const response = await fetch("/api/health?model=" + encodeURIComponent(modelName()));
        const data = await response.json();
        if (!data.reachable) {
          healthEl.textContent = data.message || "Ollama не отвечает.";
          return;
        }
        let present = "список моделей не прочитался";
        if (data.model_present === true) present = "скачана";
        if (data.model_present === false) present = "не скачана";
        let memory = "память не проверена";
        if (data.model_loaded === true) memory = "уже в памяти";
        if (data.model_loaded === false) memory = "в память ещё не загружена";
        const version = data.version ? " " + data.version : "";
        healthEl.textContent = "Ollama" + version + ". Модель " + modelName() + ": " + present + ", " + memory + ".";
      } catch (error) {
        healthEl.textContent = "Не удалось спросить статус чата.";
      }
    }
    function parseEvent(block) {
      let event = "message";
      const dataLines = [];
      for (const line of block.split("\\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim());
      }
      if (!dataLines.length) return null;
      try { return {event, data: JSON.parse(dataLines.join(""))}; }
      catch (error) { return null; }
    }
    function rollback(item) {
      const index = history.indexOf(item);
      if (index >= 0 && item.pending) history.splice(index, 1);
    }
    async function sendMessage(event) {
      event.preventDefault();
      const text = promptEl.value.trim();
      if (!text) return;
      const myId = ++requestSeq;
      if (controller) controller.abort();
      showError("");
      promptEl.value = "";
      addBubble("user", text);
      const body = addBubble("assistant", "");
      const item = {role: "user", content: text, pending: true};
      history.push(item);
      const sent = history.filter((row) => row === item || !row.pending).slice(-20).map((row) => ({role: row.role, content: row.content}));
      controller = new AbortController();
      const mine = controller;
      syncStop();
      let full = "";
      let ended = "";
      try {
        const response = await fetch("/api/chat", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({model: modelName(), messages: sent, prompt: text}),
          signal: mine.signal
        });
        if (!response.ok) {
          let message = "Запрос не принят.";
          try { const data = await response.json(); message = data.error || message; } catch (e) {}
          if (myId !== requestSeq) return;
          showError(message);
          setPhase("error", message);
          body.textContent = message;
          rollback(item);
          return;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        while (true) {
          const step = await reader.read();
          if (step.done) break;
          buffer += decoder.decode(step.value, {stream: true});
          const parts = buffer.split("\\n\\n");
          buffer = parts.pop();
          for (const part of parts) {
            const parsed = parseEvent(part);
            if (!parsed || myId !== requestSeq) continue;
            if (parsed.event === "phase") setPhase(parsed.data.phase || "loading", parsed.data.message || "");
            else if (parsed.event === "token") {
              full += parsed.data.text || "";
              body.textContent = full;
              logEl.scrollTop = logEl.scrollHeight;
            } else if (parsed.event === "done") {
              ended = "done";
              item.pending = false;
              if (full) history.push({role: "assistant", content: full, pending: false});
              setPhase("done", "Готово.");
              const metrics = parsed.data.metrics || {};
              if (metrics.load_seconds != null) {
                const hint = document.createElement("div");
                hint.className = "who";
                hint.textContent = "Загрузка модели: " + Number(metrics.load_seconds).toFixed(2).replace(".", ",") + " с";
                body.parentElement.append(hint);
              }
              refreshHealth();
            } else if (parsed.event === "cancelled") {
              ended = "cancelled";
              rollback(item);
              body.textContent = full ? full + "\\n[остановлено]" : (parsed.data.message || "Остановлено.");
              setPhase("cancelled", parsed.data.message || "Остановлено.");
            } else if (parsed.event === "error") {
              ended = "error";
              rollback(item);
              const message = parsed.data.message || "Ошибка генерации.";
              showError(message);
              setPhase("error", message);
              body.textContent = full ? full + "\\n" + message : message;
            }
          }
        }
        if (myId === requestSeq && !ended) {
          const message = "Поток оборвался, конец ответа не пришёл.";
          showError(message);
          setPhase("error", message);
          if (!full) body.textContent = message;
          rollback(item);
        }
      } catch (error) {
        if (error && error.name === "AbortError") {
          rollback(item);
          if (!full) body.textContent = "Остановлено.";
          else body.textContent = full + "\\n[остановлено]";
          if (myId === requestSeq) setPhase("cancelled", "Остановлено.");
          return;
        }
        if (myId !== requestSeq) return;
        showError("Страница потеряла связь с чатом.");
        setPhase("error", "Страница потеряла связь с чатом.");
        rollback(item);
      } finally {
        if (controller === mine) controller = null;
        syncStop();
      }
    }
    async function stopNow() {
      const mine = controller;
      if (mine) mine.abort();
      setPhase("cancelling", "Останавливаю генерацию.");
      try { await fetch("/api/cancel", {method: "POST"}); } catch (error) {}
    }
    document.querySelector("#chat").addEventListener("submit", sendMessage);
    stopEl.addEventListener("click", stopNow);
    promptEl.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        document.querySelector("#chat").requestSubmit();
      }
    });
    refreshHealth();
    setInterval(refreshHealth, 15000);
  </script>
</body>
</html>
"""

CANCEL_TEXT = {
    "replaced": "Новый запрос остановил этот ответ.",
    "user": "Остановлено.",
    "client_closed": "Соединение закрыто, генерация прервана.",
}


class ClientClosed(Exception):
    pass


def wait_client_socket(sock, timeout: float) -> str:
    """closed, open или data. На Windows нет select.poll, там остаётся select.select."""
    poll = getattr(select, "poll", None)
    if callable(poll):
        return _wait_client_poll(sock, timeout, poll)
    return _wait_client_select(sock, timeout)


def _wait_client_poll(sock, timeout: float, poll) -> str:
    poller = poll()
    try:
        poller.register(sock, select.POLLIN | select.POLLERR | select.POLLHUP)
        ready = poller.poll(int(timeout * 1000))
    except (OSError, ValueError):
        return "closed"
    if not ready:
        return "open"
    flags = ready[0][1]
    if flags & (select.POLLHUP | select.POLLERR):
        return "closed"
    if not flags & select.POLLIN:
        return "open"
    return _peek_client(sock)


def _wait_client_select(sock, timeout: float) -> str:
    try:
        readable, _, _ = select.select([sock], [], [], timeout)
    except (OSError, ValueError):
        return "closed"
    if not readable:
        return "open"
    return _peek_client(sock)


def _peek_client(sock) -> str:
    try:
        flag = socket.MSG_PEEK | getattr(socket, "MSG_DONTWAIT", 0)
        data = sock.recv(1, flag)
    except BlockingIOError:
        return "open"
    except TimeoutError:
        return "open"
    except OSError:
        return "closed"
    if data == b"":
        return "closed"
    return "data"


class AppState:
    def __init__(self, client: OllamaClient, session: ChatSession | None = None):
        self.client = client
        self.session = session or ChatSession()
        self._lock = threading.Lock()
        self.phase = "idle"
        self.phase_message = "Ожидание."
        self.generation_id: str | None = None

    def set_phase(self, gen: Generation, phase: str, message: str) -> None:
        with self._lock:
            if self.session.current() is not gen:
                return
            self.phase = phase
            self.phase_message = message
            self.generation_id = gen.id

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "policy": self.session.POLICY,
                "phase": self.phase,
                "message": self.phase_message,
                "generation_id": self.generation_id,
            }


STATE: AppState | None = None


def configure(client: OllamaClient, session: ChatSession | None = None) -> AppState:
    global STATE
    STATE = AppState(client, session)
    return STATE


def build_default() -> AppState:
    host = assert_local_ollama(os.environ.get("OLLAMA_HOST", DEFAULT_HOST))
    return configure(OllamaClient(host))


def parse_sse_chunk(buffer: str) -> tuple[list[tuple[str, dict]], str]:
    """Готовые SSE-блоки отделяются пустой строкой. Хвост остаётся в буфере."""
    events: list[tuple[str, dict]] = []
    parts = buffer.split("\n\n")
    rest = parts.pop()
    for part in parts:
        event = "message"
        data_lines: list[str] = []
        for line in part.split("\n"):
            if line.startswith("event:"):
                event = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if not data_lines:
            continue
        try:
            payload = json.loads("".join(data_lines))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            events.append((event, payload))
    return events, rest


def _options_from(payload: dict) -> dict:
    options = {"temperature": 0.2, "num_predict": 256}
    raw = payload.get("options") if isinstance(payload.get("options"), dict) else {}
    if "temperature" in raw:
        try:
            temperature = float(raw["temperature"])
        except (TypeError, ValueError):
            temperature = 0.2
        options["temperature"] = min(2.0, max(0.0, temperature))
    if "num_predict" in raw:
        try:
            limit = int(raw["num_predict"])
        except (TypeError, ValueError):
            limit = 256
        options["num_predict"] = min(512, max(1, limit))
    return options


def _clean_messages(payload: dict) -> tuple[list[dict], str]:
    messages = payload.get("messages")
    prompt = str(payload.get("prompt") or "").strip()
    cleaned: list[dict] = []
    if isinstance(messages, list) and messages:
        for item in messages:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = item.get("content")
            if role not in ("user", "assistant", "system") or not isinstance(content, str):
                continue
            text = content.strip()
            if text:
                cleaned.append({"role": role, "content": text})
    elif prompt:
        cleaned = [{"role": "user", "content": prompt}]
    if not cleaned or cleaned[-1]["role"] != "user":
        return [], "Пустой запрос"
    if len(cleaned) > 20:
        cleaned = cleaned[-20:]
    return cleaned, ""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt: str, *args) -> None:
        return

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def _json(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _bytes(self, code: int, payload: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        path = self._path()
        if path == "/":
            self._bytes(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
            return
        state = STATE
        if state is None:
            self._json(500, {"error": "Сервер не настроен"})
            return
        if path == "/api/health":
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            model = (query.get("model") or [default_model()])[0].strip() or default_model()
            self._json(200, state.client.health(model))
            return
        if path == "/api/status":
            self._json(200, state.snapshot())
            return
        self._json(404, {"error": "нет такой страницы"})

    def do_POST(self) -> None:
        path = self._path()
        state = STATE
        if state is None:
            self._json(500, {"error": "Сервер не настроен"})
            return
        if path == "/api/cancel":
            gen = state.session.cancel_active("user")
            self._json(200, {"ok": True, "cancelled": gen is not None, "id": None if gen is None else gen.id})
            return
        if path == "/api/chat":
            self._chat(state)
            return
        self._json(404, {"error": "нет такого запроса"})

    def _read_payload(self) -> tuple[dict | None, str]:
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            return None, "Тело запроса не JSON"
        if length > 64_000:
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

    def _chat(self, state: AppState) -> None:
        payload, error = self._read_payload()
        if error or payload is None:
            self._json(400, {"error": error or "Тело запроса не JSON"})
            return
        messages, error = _clean_messages(payload)
        if error:
            self._json(400, {"error": error})
            return
        model = str(payload.get("model") or default_model()).strip() or default_model()
        options = _options_from(payload)
        self.close_connection = True
        gen = state.session.begin()
        stop_watch = threading.Event()
        watcher = threading.Thread(target=self._watch_client, args=(gen, stop_watch), daemon=True)
        watcher.start()
        started = False
        finished_clean = False
        try:
            self._start_sse()
            started = True
            self._emit_phase(state, gen, "checking", "Проверяю, жива ли Ollama.")
            if gen.cancel_event.is_set():
                self._emit_cancelled(state, gen)
                return
            health = state.client.health(model)
            if gen.cancel_event.is_set():
                self._emit_cancelled(state, gen)
                return
            if not health.get("reachable"):
                self._emit_error(
                    state,
                    gen,
                    str(health.get("kind") or "unreachable"),
                    str(health.get("message") or "Ollama не отвечает."),
                )
                return
            if health.get("model_present") is False:
                failure = map_failure(
                    http_status=404,
                    error=f"model '{model}' not found",
                    saw_text=False,
                    cancelled=False,
                    cause=None,
                )
                self._emit_error(state, gen, str(failure["kind"]), str(failure["message"]))
                return
            if health.get("model_loaded"):
                self._emit_phase(state, gen, "loading", "Модель уже в памяти. Жду первые токены.")
            else:
                self._emit_phase(
                    state,
                    gen,
                    "loading",
                    "Модель не в памяти. Загрузка может занять несколько секунд.",
                )
            stream = state.client.chat_stream(
                model,
                messages,
                gen.cancel_event,
                options=options,
                on_transport=lambda transport: gen.bind_close(transport.close),
            )
            try:
                finished_clean = self._pump(state, gen, stream)
            finally:
                stream.close()
        except ClientClosed:
            gen.cancel(gen.reason or "client_closed")
        finally:
            stop_watch.set()
            if not finished_clean:
                gen.cancel(gen.reason or "client_closed")
            state.session.finish(gen)
            if started:
                try:
                    self._end_sse()
                except ClientClosed:
                    pass

    def _pump(self, state: AppState, gen: Generation, stream) -> bool:
        saw = False
        for event in stream:
            if gen.cancel_event.is_set() and event.get("type") not in ("cancelled", "error", "done"):
                self._emit_cancelled(state, gen)
                return False
            kind = event.get("type")
            if kind == "token":
                if not saw:
                    self._emit_phase(state, gen, "generating", "Ответ печатается.")
                    saw = True
                self._sse("token", {"text": event.get("text") or ""})
            elif kind == "done":
                self._emit_phase(state, gen, "done", "Готово.")
                self._sse(
                    "done",
                    {"metrics": event.get("metrics") or {}, "done_reason": event.get("done_reason") or ""},
                )
                return True
            elif kind == "cancelled":
                self._emit_cancelled(state, gen)
                return False
            elif kind == "error":
                self._emit_error(
                    state,
                    gen,
                    str(event.get("kind") or "http_error"),
                    str(event.get("message") or "Ошибка генерации."),
                )
                return False
        if gen.cancel_event.is_set():
            self._emit_cancelled(state, gen)
        else:
            self._emit_error(
                state,
                gen,
                "stream_died" if saw else "bad_response",
                "Поток закрылся без конца ответа." if saw else "Ответ Ollama не удалось разобрать.",
            )
        return False

    def _watch_client(self, gen: Generation, stop: threading.Event) -> None:
        """Вкладка закрылась: пустое чтение или обрыв сокета, генерацию рвём."""
        sock = self.connection
        while not gen.cancel_event.is_set() and not stop.is_set():
            if wait_client_socket(sock, 0.2) == "closed":
                gen.cancel("client_closed")
                return

    def _start_sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

    def _chunk(self, data: bytes) -> None:
        if not data:
            return
        try:
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii") + data + b"\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            raise ClientClosed() from None
        except OSError as error:
            if getattr(error, "errno", None) in (32, 104, 54) or "Broken pipe" in str(error):
                raise ClientClosed() from error
            raise

    def _sse(self, event: str, payload: dict) -> None:
        raw = f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")
        self._chunk(raw)

    def _end_sse(self) -> None:
        try:
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            raise ClientClosed() from None
        except OSError as error:
            raise ClientClosed() from error

    def _emit_phase(self, state: AppState, gen: Generation, phase: str, message: str) -> None:
        state.set_phase(gen, phase, message)
        self._sse("phase", {"phase": phase, "message": message})

    def _emit_cancelled(self, state: AppState, gen: Generation) -> None:
        reason = gen.reason or "user"
        message = CANCEL_TEXT.get(reason, "Генерация остановлена.")
        state.set_phase(gen, "cancelled", message)
        self._sse("cancelled", {"reason": reason, "message": message})

    def _emit_error(self, state: AppState, gen: Generation, kind: str, message: str) -> None:
        state.set_phase(gen, "error", message)
        self._sse("error", {"kind": kind, "message": message})


def make_server(port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def main() -> None:
    try:
        build_default()
    except ValueError as error:
        print(error)
        raise SystemExit(2) from error
    port = int(os.environ.get("PORT", "8766"))
    server = make_server(port)
    assert STATE is not None
    print(f"Чат: http://127.0.0.1:{port}")
    print(f"Ollama: {STATE.client.host}")
    print(f"Модель: {default_model()}")
    print("Политика: новый запрос отменяет текущую генерацию.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")
        STATE.session.cancel_active("user")
        server.shutdown()


if __name__ == "__main__":
    main()
