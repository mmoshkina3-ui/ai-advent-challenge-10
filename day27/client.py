"""Потоковый клиент локальной Ollama.

Единственный адрес, куда уходят запросы, задаётся при создании клиента.
По умолчанию это http://127.0.0.1:11434. Облачные LLM отсюда не вызываются.
"""

from __future__ import annotations

import json
import socket
import threading
import urllib.parse
from collections.abc import Callable, Iterator

import http.client

DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:0.5b"
DEFAULT_STREAM_TIMEOUT = 180.0

_BLOCKED_HOSTS = (
    "openai.com",
    "openrouter.ai",
    "api.deepseek.com",
    "anthropic.com",
    "generativelanguage.googleapis.com",
)

_MEMORY_NEEDLES = (
    "out of memory",
    "oom",
    "cannot allocate",
    "more system memory",
    "not enough memory",
    "insufficient memory",
    "cuda out of memory",
    "model failed to load",
    "failed to load",
    "unable to load",
    "signal: killed",
)

_KIND_TEXT = {
    "model_missing": "Модель не найдена. Скачай её командой ollama pull или проверь имя.",
    "unreachable": "Ollama не отвечает. Запусти ollama serve на этой машине.",
    "timeout": "Ollama не успела ответить. Загрузка модели могла зависнуть.",
    "load_error": "Модель не загрузилась. Часто это нехватка памяти.",
    "stream_died": "Генерация оборвалась на середине ответа.",
    "http_error": "Ollama вернула ошибку.",
    "bad_response": "Ответ Ollama не удалось разобрать.",
    "cancelled": "Генерация остановлена.",
}


def normalize_host(value: str) -> str:
    raw = (value or "").strip().rstrip("/")
    if not raw:
        raw = "127.0.0.1:11434"
    if not raw.startswith("http://") and not raw.startswith("https://"):
        raw = "http://" + raw
    return raw


def assert_local_ollama(value: str) -> str:
    """Оставляем только адрес Ollama. Известные облачные хосты отвергаем."""
    host = normalize_host(value)
    lowered = host.lower()
    for blocked in _BLOCKED_HOSTS:
        if blocked in lowered:
            raise ValueError(f"Чат ходит только в локальную Ollama, не в {blocked}.")
    return host


def default_model() -> str:
    import os

    raw = os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL).strip()
    return raw or DEFAULT_MODEL


def same_model(left: str, right: str) -> bool:
    def key(name: str) -> str:
        parts = (name or "").strip().split(":")
        if len(parts) >= 2:
            return parts[0] + ":" + parts[1]
        return parts[0]

    folded = key(left)
    return bool(folded) and folded == key(right)


def decode_body(raw: str) -> dict:
    try:
        body = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {"error": raw.strip() or "ответ не JSON"}
    if isinstance(body, dict):
        return body
    return {"error": raw.strip() or "ответ не объект"}


def _optional_int(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def metrics_from_body(body: dict) -> dict:
    """Тайминги из финального JSON. Нет чисел - нет скорости, ноль не подставляем."""
    eval_count = _optional_int(body.get("eval_count"))
    eval_duration = _optional_int(body.get("eval_duration"))
    prompt_count = _optional_int(body.get("prompt_eval_count"))
    prompt_duration = _optional_int(body.get("prompt_eval_duration"))
    load_duration = _optional_int(body.get("load_duration"))
    total_duration = _optional_int(body.get("total_duration"))
    return {
        "eval_count": eval_count,
        "eval_duration_ns": eval_duration,
        "prompt_eval_count": prompt_count,
        "prompt_eval_duration_ns": prompt_duration,
        "load_duration_ns": load_duration,
        "total_duration_ns": total_duration,
        "load_seconds": None if load_duration is None else load_duration / 1_000_000_000,
        "total_seconds": None if total_duration is None else total_duration / 1_000_000_000,
        "eval_tokens_per_second": _tokens_per_second(eval_count, eval_duration),
        "prompt_tokens_per_second": _tokens_per_second(prompt_count, prompt_duration),
    }


def _tokens_per_second(count: int | None, duration_ns: int | None) -> float | None:
    if count is None or duration_ns is None:
        return None
    if count <= 0 or duration_ns <= 0:
        return None
    return count / (duration_ns / 1_000_000_000)


def parse_stream_line(raw: str) -> dict:
    """Одна строка NDJSON из /api/chat или /api/generate."""
    text = (raw or "").strip()
    if not text:
        return {"type": "empty"}
    try:
        body = json.loads(text)
    except json.JSONDecodeError:
        return {"type": "bad_line", "error": "строка не JSON"}
    if not isinstance(body, dict):
        return {"type": "bad_line", "error": "ожидался объект"}
    error = body.get("error")
    if error:
        return {"type": "error", "error": error if isinstance(error, str) else str(error)}
    piece = ""
    message = body.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        piece = message["content"]
    elif isinstance(body.get("response"), str):
        piece = body["response"]
    if body.get("done"):
        reason = body.get("done_reason")
        return {
            "type": "done",
            "text": piece,
            "metrics": metrics_from_body(body),
            "done_reason": reason if isinstance(reason, str) else "",
        }
    if piece:
        return {"type": "token", "text": piece}
    return {"type": "tick"}


def map_failure(
    *,
    http_status: int | None,
    error: str,
    saw_text: bool,
    cancelled: bool,
    cause: str | None,
) -> dict:
    """Код, текст и момент обрыва -> событие, которое можно показать в интерфейсе."""
    detail = (error or "").strip()
    if cancelled or cause == "cancelled":
        return {
            "type": "cancelled",
            "kind": "cancelled",
            "phase": "cancelled",
            "message": _KIND_TEXT["cancelled"],
            "detail": detail,
            "http_status": http_status,
        }
    kind = _classify(http_status, detail, cause, saw_text)
    return {
        "type": "error",
        "kind": kind,
        "phase": "error",
        "message": _public_message(kind, detail),
        "detail": detail,
        "http_status": http_status,
    }


def _classify(http_status: int | None, detail: str, cause: str | None, saw_text: bool) -> str:
    lowered = detail.lower()
    if cause == "timeout" or lowered.startswith("timeout:") or "timed out" in lowered:
        return "stream_died" if saw_text else "timeout"
    if cause == "unreachable" or lowered.startswith("unreachable:"):
        return "stream_died" if saw_text else "unreachable"
    if cause == "reset":
        return "stream_died" if saw_text else "unreachable"
    if cause == "bad_response":
        return "stream_died" if saw_text else "bad_response"
    if http_status == 404 or "not found" in lowered or "no such model" in lowered:
        return "model_missing"
    if any(needle in lowered for needle in _MEMORY_NEEDLES):
        return "load_error"
    if saw_text:
        return "stream_died"
    if http_status and http_status >= 500:
        return "load_error"
    if http_status == 0:
        return "unreachable"
    if http_status and http_status >= 400:
        return "http_error"
    return "http_error"


def _public_message(kind: str, detail: str) -> str:
    base = _KIND_TEXT[kind]
    extra = (detail or "").strip()
    if not extra or extra.lower() in base.lower():
        return base
    if len(extra) > 240:
        extra = extra[:240] + "..."
    return base + " " + extra


def _response_socket(response: http.client.HTTPResponse | None):
    """Сокет, на котором висит тело ответа. У HTTP/1.1 с Connection: close conn.sock уже пустой."""
    if response is None:
        return None
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None) if fp is not None else None
    sock = getattr(raw, "_sock", None) if raw is not None else None
    return sock


class StreamOpen:
    def __init__(self, status: int, lines: Iterator[str] | None, error_body: str | None):
        self.status = status
        self.lines = lines
        self.error_body = error_body


class HttpTransport:
    """Один POST /api/chat. close() рвёт сокет, чтобы Ollama прекратила генерацию."""

    def __init__(self, host: str, timeout: float = DEFAULT_STREAM_TIMEOUT):
        self.host = assert_local_ollama(host)
        self.timeout = timeout
        self._lock = threading.Lock()
        self._conn: http.client.HTTPConnection | None = None
        self._response: http.client.HTTPResponse | None = None
        self.closed = False

    def close(self) -> None:
        with self._lock:
            self.closed = True
            conn = self._conn
            response = self._response
            self._conn = None
            self._response = None
        self._shutdown(response, conn)

    def _shutdown(self, response: http.client.HTTPResponse | None, conn: http.client.HTTPConnection | None) -> None:
        sock = _response_socket(response)
        if sock is None and conn is not None:
            sock = getattr(conn, "sock", None)
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        if response is not None:
            try:
                response.close()
            except OSError:
                pass
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def _open(self, timeout: float) -> http.client.HTTPConnection:
        parsed = urllib.parse.urlparse(self.host)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        hostname = parsed.hostname or "127.0.0.1"
        if parsed.scheme == "https":
            return http.client.HTTPSConnection(hostname, port, timeout=timeout)
        return http.client.HTTPConnection(hostname, port, timeout=timeout)

    def get_json(self, path: str, timeout: float) -> tuple[int, dict]:
        conn = self._open(timeout)
        response = None
        try:
            conn.request("GET", path, headers={"Accept": "application/json", "Connection": "close"})
            response = conn.getresponse()
            raw = response.read().decode("utf-8", errors="replace")
            body = decode_body(raw)
            if response.status >= 400 and not body.get("error"):
                body["error"] = raw.strip() or f"HTTP {response.status}"
            return response.status, body
        except TimeoutError as error:
            return 0, {"error": f"timeout: {error}", "cause": "timeout"}
        except OSError as error:
            if "timed out" in str(error).lower():
                return 0, {"error": f"timeout: {error}", "cause": "timeout"}
            return 0, {"error": f"unreachable: {error}", "cause": "unreachable"}
        except http.client.HTTPException as error:
            return 0, {"error": f"bad_response: {error}", "cause": "bad_response"}
        finally:
            if response is not None:
                try:
                    response.close()
                except OSError:
                    pass
            try:
                conn.close()
            except OSError:
                pass

    def stream_post(self, path: str, payload: dict, cancel_event: threading.Event) -> StreamOpen:
        if cancel_event.is_set() or self.closed:
            return StreamOpen(0, iter(()), "cancelled")
        conn = self._open(self.timeout)
        with self._lock:
            if self.closed or cancel_event.is_set():
                try:
                    conn.close()
                except OSError:
                    pass
                return StreamOpen(0, iter(()), "cancelled")
            self._conn = conn
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            conn.request(
                "POST",
                path,
                body=data,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/x-ndjson",
                    "Connection": "close",
                },
            )
            response = conn.getresponse()
        except TimeoutError as error:
            self.close()
            raise TimeoutError(str(error)) from error
        except OSError:
            self.close()
            raise
        with self._lock:
            if self.closed:
                already = True
            else:
                already = False
                self._response = response
        if already:
            self._shutdown(response, None)
            return StreamOpen(0, iter(()), "cancelled")
        status = response.status
        if status >= 400:
            raw = response.read().decode("utf-8", errors="replace")
            self.close()
            return StreamOpen(status, None, raw)

        def lines() -> Iterator[str]:
            try:
                while True:
                    if cancel_event.is_set():
                        return
                    chunk = response.readline()
                    if not chunk:
                        return
                    yield chunk.decode("utf-8", errors="replace")
            finally:
                self.close()

        return StreamOpen(status, lines(), None)


class OllamaClient:
    def __init__(
        self,
        host: str = DEFAULT_HOST,
        transport_factory: Callable[[], HttpTransport] | None = None,
        timeout: float = DEFAULT_STREAM_TIMEOUT,
    ):
        self.host = assert_local_ollama(host)
        self.timeout = timeout
        self.transport_factory = transport_factory or (lambda: HttpTransport(self.host, timeout=timeout))

    def get_json(self, path: str, timeout: float = 2.0) -> tuple[int, dict]:
        transport = self.transport_factory()
        try:
            return transport.get_json(path, timeout)
        finally:
            transport.close()

    def health(self, model: str) -> dict:
        status, version = self.get_json("/api/version", timeout=2.0)
        if status != 200:
            failure = map_failure(
                http_status=status or None,
                error=str(version.get("error") or "Ollama не отвечает"),
                saw_text=False,
                cancelled=False,
                cause=version.get("cause") if isinstance(version.get("cause"), str) else None,
            )
            return {
                "reachable": False,
                "model": model,
                "model_present": None,
                "model_loaded": None,
                "version": None,
                "models": [],
                **failure,
            }
        tag_status, tags = self.get_json("/api/tags", timeout=3.0)
        names: list[str] = []
        present = None
        if tag_status == 200:
            for item in tags.get("models") or []:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    names.append(item["name"])
            present = any(same_model(name, model) for name in names)
        ps_status, ps = self.get_json("/api/ps", timeout=3.0)
        loaded = None
        if ps_status == 200:
            running: list[str] = []
            for item in ps.get("models") or []:
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    running.append(item["name"])
            loaded = any(same_model(name, model) for name in running)
        version_text = version.get("version") if isinstance(version.get("version"), str) else ""
        return {
            "reachable": True,
            "type": "health",
            "kind": "ok",
            "phase": "ready",
            "message": "Ollama отвечает.",
            "detail": "",
            "http_status": 200,
            "model": model,
            "model_present": present,
            "model_loaded": loaded,
            "version": version_text,
            "models": names,
        }

    def chat_stream(
        self,
        model: str,
        messages: list[dict],
        cancel_event: threading.Event,
        *,
        options: dict | None = None,
        on_transport: Callable[[HttpTransport], None] | None = None,
    ) -> Iterator[dict]:
        """События token, done, error, cancelled. stream в теле запроса всегда true."""
        transport = self.transport_factory()
        if on_transport is not None:
            on_transport(transport)
        saw = False
        try:
            if cancel_event.is_set():
                yield {"type": "cancelled"}
                return
            payload = {
                "model": model,
                "messages": messages,
                "stream": True,
                "keep_alive": "10m",
                "options": options or {"temperature": 0.2, "num_predict": 256},
            }
            try:
                opened = transport.stream_post("/api/chat", payload, cancel_event)
            except TimeoutError as error:
                yield self._transport_failure(cancel_event, saw, f"timeout: {error}", "timeout")
                return
            except OSError as error:
                cause = "timeout" if "timed out" in str(error).lower() else ("reset" if saw else "unreachable")
                yield self._transport_failure(cancel_event, saw, f"{cause}: {error}", cause)
                return
            if cancel_event.is_set():
                yield {"type": "cancelled"}
                return
            if opened.status >= 400 or opened.status == 0:
                if opened.error_body == "cancelled" or cancel_event.is_set():
                    yield {"type": "cancelled"}
                    return
                body = decode_body(opened.error_body or "")
                cause = body.get("cause") if isinstance(body.get("cause"), str) else None
                error = body.get("error") or opened.error_body or f"HTTP {opened.status}"
                yield map_failure(
                    http_status=opened.status or None,
                    error=str(error),
                    saw_text=False,
                    cancelled=False,
                    cause=cause,
                )
                return
            if opened.lines is None:
                yield map_failure(
                    http_status=opened.status,
                    error="пустой поток",
                    saw_text=False,
                    cancelled=False,
                    cause="bad_response",
                )
                return
            try:
                for line in opened.lines:
                    if cancel_event.is_set():
                        yield {"type": "cancelled"}
                        return
                    parsed = parse_stream_line(line)
                    if parsed["type"] in ("empty", "tick", "bad_line"):
                        continue
                    if parsed["type"] == "token":
                        saw = True
                        yield parsed
                        continue
                    if parsed["type"] == "done":
                        if parsed.get("text"):
                            saw = True
                            yield {"type": "token", "text": parsed["text"]}
                        yield {
                            "type": "done",
                            "text": "",
                            "metrics": parsed.get("metrics") or {},
                            "done_reason": parsed.get("done_reason") or "",
                        }
                        return
                    if parsed["type"] == "error":
                        yield map_failure(
                            http_status=None,
                            error=str(parsed.get("error") or ""),
                            saw_text=saw,
                            cancelled=False,
                            cause=None,
                        )
                        return
            except TimeoutError as error:
                yield self._transport_failure(cancel_event, saw, f"timeout: {error}", "timeout")
                return
            except OSError as error:
                cause = "timeout" if "timed out" in str(error).lower() else "reset"
                yield self._transport_failure(cancel_event, saw, f"{cause}: {error}", cause)
                return
            except http.client.HTTPException as error:
                yield self._transport_failure(cancel_event, saw, f"bad_response: {error}", "bad_response")
                return
            except AttributeError as error:
                # close() обнуляет сокет, пока readline ещё в другом потоке.
                if cancel_event.is_set() or transport.closed:
                    yield {"type": "cancelled"}
                    return
                raise error
            if cancel_event.is_set():
                yield {"type": "cancelled"}
                return
            if saw:
                yield map_failure(
                    http_status=None,
                    error="поток закрылся до done",
                    saw_text=True,
                    cancelled=False,
                    cause="reset",
                )
            else:
                yield map_failure(
                    http_status=None,
                    error="пустой поток",
                    saw_text=False,
                    cancelled=False,
                    cause="bad_response",
                )
        finally:
            transport.close()

    def _transport_failure(self, cancel_event: threading.Event, saw: bool, error: str, cause: str) -> dict:
        if cancel_event.is_set():
            return {"type": "cancelled"}
        return map_failure(
            http_status=None,
            error=error,
            saw_text=saw,
            cancelled=False,
            cause=cause,
        )
