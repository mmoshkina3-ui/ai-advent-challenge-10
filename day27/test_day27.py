"""Проверка локального чата: python -m unittest test_day27.py

Живая модель не нужна и не скачивается. Поток, отмена и ошибки разбираются на заглушках.
Если Ollama не запущена, тест к ней пропускается.
"""

from __future__ import annotations

import json
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import http.client

import app as app_module
from app import PAGE, configure, make_server, wait_client_socket
from client import (
    OllamaClient,
    StreamOpen,
    assert_local_ollama,
    map_failure,
    metrics_from_body,
    parse_stream_line,
    same_model,
)
from record import (
    CANCEL_PROMPT,
    LONG_PROMPT,
    MISSING_MODEL,
    SECOND_PROMPT,
    SHORT_PROMPT,
    _cpu_from_cim,
    _cpu_from_cpuinfo,
    _cpu_from_wmic,
    _decode_command,
    _mem_from_meminfo,
    _windows_cpu_name,
    collect,
    render_report,
)
from session import ChatSession


def _line(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False)


class ParseTests(unittest.TestCase):
    def test_chat_token_and_done_metrics(self):
        token = parse_stream_line(_line({"message": {"role": "assistant", "content": "Па"}, "done": False}))
        self.assertEqual(token, {"type": "token", "text": "Па"})
        done = parse_stream_line(
            _line(
                {
                    "message": {"role": "assistant", "content": "риж"},
                    "done": True,
                    "done_reason": "stop",
                    "eval_count": 2,
                    "eval_duration": 500_000_000,
                    "load_duration": 1_000_000_000,
                }
            )
        )
        self.assertEqual(done["type"], "done")
        self.assertEqual(done["text"], "риж")
        self.assertEqual(done["done_reason"], "stop")
        self.assertEqual(done["metrics"]["eval_tokens_per_second"], 4.0)
        self.assertEqual(done["metrics"]["load_seconds"], 1.0)

    def test_generate_response_field(self):
        parsed = parse_stream_line(_line({"response": "да", "done": False}))
        self.assertEqual(parsed["type"], "token")
        self.assertEqual(parsed["text"], "да")

    def test_error_object_and_junk(self):
        self.assertEqual(parse_stream_line("").get("type"), "empty")
        self.assertEqual(parse_stream_line("   ").get("type"), "empty")
        bad = parse_stream_line("не json")
        self.assertEqual(bad["type"], "bad_line")
        err = parse_stream_line(_line({"error": "model 'x' not found"}))
        self.assertEqual(err["type"], "error")
        self.assertIn("not found", err["error"])

    def test_speed_needs_both_numbers(self):
        self.assertIsNone(metrics_from_body({"eval_count": 5})["eval_tokens_per_second"])
        self.assertIsNone(metrics_from_body({"eval_count": 5, "eval_duration": 0})["eval_tokens_per_second"])
        self.assertIsNone(metrics_from_body({})["load_seconds"])

    def test_same_model_ignores_latest(self):
        self.assertTrue(same_model("qwen2.5:0.5b", "qwen2.5:0.5b:latest"))
        self.assertFalse(same_model("qwen2.5:0.5b", "qwen2.5:3b"))


class MapTests(unittest.TestCase):
    def test_missing_model(self):
        event = map_failure(
            http_status=404,
            error="model 'qwen' not found, try pulling it first",
            saw_text=False,
            cancelled=False,
            cause=None,
        )
        self.assertEqual(event["kind"], "model_missing")
        self.assertIn("не найдена", event["message"])

    def test_unreachable_and_timeout(self):
        down = map_failure(http_status=0, error="unreachable: refused", saw_text=False, cancelled=False, cause="unreachable")
        self.assertEqual(down["kind"], "unreachable")
        slow = map_failure(http_status=None, error="timeout: timed out", saw_text=False, cancelled=False, cause="timeout")
        self.assertEqual(slow["kind"], "timeout")

    def test_load_error_and_mid_stream(self):
        oom = map_failure(
            http_status=500,
            error="model requires more system memory than is available",
            saw_text=False,
            cancelled=False,
            cause=None,
        )
        self.assertEqual(oom["kind"], "load_error")
        died = map_failure(http_status=None, error="reset: boom", saw_text=True, cancelled=False, cause="reset")
        self.assertEqual(died["kind"], "stream_died")
        self.assertIn("середине", died["message"])

    def test_cancel_wins(self):
        event = map_failure(http_status=None, error="reset", saw_text=True, cancelled=True, cause="reset")
        self.assertEqual(event["type"], "cancelled")
        self.assertEqual(event["kind"], "cancelled")


class ScriptTransport:
    def __init__(self, status: int, lines: list[str] | None = None, error_body: str | None = None, fail_at: int | None = None):
        self.status = status
        self.lines = lines or []
        self.error_body = error_body
        self.fail_at = fail_at
        self.closed = False
        self.path = ""
        self.payload = None

    def close(self) -> None:
        self.closed = True

    def get_json(self, path: str, timeout: float) -> tuple[int, dict]:
        raise AssertionError(path)

    def stream_post(self, path: str, payload: dict, cancel_event: threading.Event) -> StreamOpen:
        self.path = path
        self.payload = payload
        if self.status >= 400 or self.status == 0:
            return StreamOpen(self.status, None, self.error_body)
        lines = self.lines
        fail_at = self.fail_at

        def generate():
            for index, line in enumerate(lines):
                if cancel_event.is_set():
                    return
                if fail_at is not None and index >= fail_at:
                    raise ConnectionResetError("reset")
                yield line

        return StreamOpen(self.status, generate(), None)


class ClientStreamTests(unittest.TestCase):
    def test_payload_is_streaming_chat(self):
        transport = ScriptTransport(
            200,
            [
                _line({"message": {"content": "ок"}, "done": False}),
                _line({"message": {"content": ""}, "done": True, "eval_count": 1, "eval_duration": 1_000_000_000}),
            ],
        )
        client = OllamaClient("http://127.0.0.1:11434", transport_factory=lambda: transport)
        events = list(client.chat_stream("qwen2.5:0.5b", [{"role": "user", "content": "привет"}], threading.Event()))
        self.assertEqual(transport.path, "/api/chat")
        self.assertTrue(transport.payload["stream"])
        self.assertEqual(events[0]["text"], "ок")
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["metrics"]["eval_tokens_per_second"], 1.0)
        self.assertTrue(transport.closed)

    def test_done_chunk_keeps_last_token(self):
        transport = ScriptTransport(200, [_line({"message": {"content": "Париж"}, "done": True, "done_reason": "stop"})])
        client = OllamaClient(transport_factory=lambda: transport)
        events = list(client.chat_stream("qwen2.5:0.5b", [{"role": "user", "content": "x"}], threading.Event()))
        self.assertEqual([item["type"] for item in events], ["token", "done"])
        self.assertEqual(events[0]["text"], "Париж")

    def test_bad_line_does_not_drop_the_rest(self):
        transport = ScriptTransport(
            200,
            ["мусор", _line({"message": {"content": "а"}, "done": False}), _line({"done": True})],
        )
        client = OllamaClient(transport_factory=lambda: transport)
        events = list(client.chat_stream("m", [{"role": "user", "content": "x"}], threading.Event()))
        self.assertEqual(events[0]["text"], "а")
        self.assertEqual(events[-1]["type"], "done")

    def test_http_404_maps_to_missing_model(self):
        transport = ScriptTransport(404, error_body=_line({"error": "model 'missing' not found"}))
        client = OllamaClient(transport_factory=lambda: transport)
        events = list(client.chat_stream("missing", [{"role": "user", "content": "x"}], threading.Event()))
        self.assertEqual(events[-1]["kind"], "model_missing")

    def test_reset_after_token_is_stream_died(self):
        transport = ScriptTransport(200, [_line({"message": {"content": "раз"}, "done": False}), "ещё"], fail_at=1)
        client = OllamaClient(transport_factory=lambda: transport)
        events = list(client.chat_stream("m", [{"role": "user", "content": "x"}], threading.Event()))
        self.assertEqual(events[0]["type"], "token")
        self.assertEqual(events[-1]["kind"], "stream_died")

    def test_cancel_during_lines(self):
        transport = ScriptTransport(
            200,
            [_line({"message": {"content": "а"}, "done": False}), _line({"message": {"content": "б"}, "done": False})],
        )
        cancel = threading.Event()
        original = transport.stream_post

        def wrapped(path, payload, cancel_event):
            opened = original(path, payload, cancel_event)

            def lines():
                for index, line in enumerate(opened.lines):
                    if index == 1:
                        cancel.set()
                    yield line

            return StreamOpen(opened.status, lines(), None)

        transport.stream_post = wrapped
        client = OllamaClient(transport_factory=lambda: transport)
        events = list(client.chat_stream("m", [{"role": "user", "content": "x"}], cancel))
        self.assertEqual(events[0]["text"], "а")
        self.assertEqual(events[-1]["type"], "cancelled")

    def test_cloud_host_is_rejected(self):
        with self.assertRaises(ValueError):
            assert_local_ollama("https://api.openai.com/v1")
        with self.assertRaises(ValueError):
            OllamaClient("https://openrouter.ai/api")


class TableTransport:
    def __init__(self, table: dict):
        self.table = table

    def close(self) -> None:
        return

    def get_json(self, path: str, timeout: float) -> tuple[int, dict]:
        return self.table[path]


class HealthTests(unittest.TestCase):
    def test_health_sees_model_and_memory(self):
        table = {
            "/api/version": (200, {"version": "0.0.0-test"}),
            "/api/tags": (200, {"models": [{"name": "qwen2.5:0.5b"}]}),
            "/api/ps": (200, {"models": []}),
        }
        client = OllamaClient(transport_factory=lambda: TableTransport(table))
        health = client.health("qwen2.5:0.5b")
        self.assertTrue(health["reachable"])
        self.assertTrue(health["model_present"])
        self.assertFalse(health["model_loaded"])
        self.assertEqual(health["version"], "0.0.0-test")

    def test_health_when_port_is_closed(self):
        client = OllamaClient("http://127.0.0.1:9", timeout=2)
        health = client.health("qwen2.5:0.5b")
        if health.get("reachable"):
            self.skipTest("порт 9 неожиданно открыт")
        self.assertEqual(health["kind"], "unreachable")
        self.assertIn("не отвечает", health["message"])


class SessionTests(unittest.TestCase):
    def test_second_begin_cancels_and_closes_the_first(self):
        session = ChatSession()
        first = session.begin()
        closed = []
        first.bind_close(lambda: closed.append("first"))
        second = session.begin()
        self.assertTrue(first.cancel_event.is_set())
        self.assertEqual(first.reason, "replaced")
        self.assertFalse(second.cancel_event.is_set())
        self.assertEqual(closed, ["first"])
        session.finish(first)
        self.assertIs(session.current(), second)

    def test_late_close_does_not_replace_the_new_one(self):
        session = ChatSession()
        first = session.begin()
        second = session.begin()
        first.cancel("client_closed")
        self.assertEqual(first.reason, "replaced")
        self.assertFalse(second.cancel_event.is_set())

    def test_user_cancel_closes_once(self):
        session = ChatSession()
        gen = session.begin()
        closed = []
        gen.bind_close(lambda: closed.append(1))
        self.assertIs(session.cancel_active("user"), gen)
        self.assertEqual(gen.reason, "user")
        gen.cancel("client_closed")
        self.assertEqual(closed, [1])
        self.assertEqual(gen.reason, "user")

    def test_bind_after_cancel_still_closes(self):
        session = ChatSession()
        gen = session.begin()
        gen.cancel("user")
        closed = []
        gen.bind_close(lambda: closed.append("late"))
        self.assertEqual(closed, ["late"])
        self.assertIs(session.cancel_active("user"), gen)


class AppClient:
    def __init__(self, script):
        self.script = script
        self.calls = 0
        self.closed = []

    def health(self, model: str) -> dict:
        if model == MISSING_MODEL:
            return {
                "reachable": True,
                "model_present": False,
                "model_loaded": False,
                "version": "9.9.9-test",
                "model": model,
                "message": "Ollama отвечает.",
                "kind": "ok",
            }
        return {
            "reachable": True,
            "model_present": True,
            "model_loaded": False,
            "version": "9.9.9-test",
            "model": model,
            "message": "Ollama отвечает.",
            "kind": "ok",
        }

    def chat_stream(self, model, messages, cancel_event, options=None, on_transport=None):
        class Transport:
            def close(_self):
                self.closed.append(model)

        if on_transport is not None:
            on_transport(Transport())
        prompt = messages[-1]["content"]
        if prompt in (LONG_PROMPT, CANCEL_PROMPT):
            yield {"type": "token", "text": "1"}
            while not cancel_event.is_set():
                time.sleep(0.02)
            yield {"type": "cancelled"}
            return
        if prompt == SECOND_PROMPT:
            text = "Синий"
        else:
            text = "Париж"
        yield {"type": "token", "text": text}
        yield {
            "type": "done",
            "metrics": {
                "eval_count": 1,
                "eval_duration_ns": 500_000_000,
                "eval_tokens_per_second": 2.0,
                "load_seconds": 0.25,
                "load_duration_ns": 250_000_000,
            },
            "done_reason": "stop",
        }


class DownClient:
    def health(self, model: str) -> dict:
        failure = map_failure(
            http_status=0,
            error="unreachable: refused",
            saw_text=False,
            cancelled=False,
            cause="unreachable",
        )
        return {"reachable": False, "model": model, "model_present": None, "model_loaded": None, "version": None, **failure}

    def chat_stream(self, *args, **kwargs):
        raise AssertionError("генерация не должна стартовать, если Ollama недоступна")


class HoldClient:
    def __init__(self):
        self.closed = threading.Event()
        self.started = threading.Event()

    def health(self, model: str) -> dict:
        return {
            "reachable": True,
            "model_present": True,
            "model_loaded": True,
            "version": "hold",
            "model": model,
            "message": "ok",
            "kind": "ok",
        }

    def chat_stream(self, model, messages, cancel_event, options=None, on_transport=None):
        class Transport:
            def close(_self):
                self.closed.set()

        if on_transport is not None:
            on_transport(Transport())
        self.started.set()
        while not cancel_event.is_set():
            time.sleep(0.02)
        yield {"type": "cancelled"}


def serve(client):
    configure(client)
    server = make_server(0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def stop(server, thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


def read_events(port: int, payload: dict, timeout: float = 5) -> list[dict]:
    from record import post_events

    events, _wall, _ttft = post_events(port, payload, timeout)
    return events


class AppTests(unittest.TestCase):
    def test_page_stays_on_local_chat(self):
        self.assertNotIn("openai", PAGE.lower())
        self.assertNotIn("openrouter", PAGE.lower())
        self.assertIn("/api/chat", PAGE)
        self.assertIn('split("\\n\\n")', PAGE)
        self.assertIn("новый текст", PAGE)

    def test_loading_phase_then_tokens(self):
        server, thread = serve(AppClient(None))
        try:
            events = read_events(server.server_address[1], {"prompt": SHORT_PROMPT, "model": "qwen2.5:0.5b"})
        finally:
            stop(server, thread)
        names = [item["event"] for item in events]
        phases = [item["data"].get("phase") for item in events if item["event"] == "phase"]
        self.assertIn("loading", phases)
        self.assertLess(names.index("phase"), names.index("token"))
        self.assertEqual("".join(item["data"].get("text", "") for item in events if item["event"] == "token"), "Париж")
        done = [item for item in events if item["event"] == "done"]
        self.assertEqual(done[-1]["data"]["metrics"]["eval_tokens_per_second"], 2.0)
        self.assertIn("несколько секунд", " ".join(item["data"].get("message", "") for item in events if item["event"] == "phase"))

    def test_missing_model_is_an_error_event(self):
        server, thread = serve(AppClient(None))
        try:
            events = read_events(server.server_address[1], {"prompt": "ping", "model": MISSING_MODEL})
        finally:
            stop(server, thread)
        errors = [item for item in events if item["event"] == "error"]
        self.assertTrue(errors)
        self.assertEqual(errors[-1]["data"]["kind"], "model_missing")
        self.assertIn("не найдена", errors[-1]["data"]["message"])

    def test_down_ollama_is_shown(self):
        server, thread = serve(DownClient())
        try:
            events = read_events(server.server_address[1], {"prompt": "ping", "model": "qwen2.5:0.5b"})
        finally:
            stop(server, thread)
        errors = [item for item in events if item["event"] == "error"]
        self.assertEqual(errors[-1]["data"]["kind"], "unreachable")

    def test_empty_prompt_is_400(self):
        server, thread = serve(AppClient(None))
        port = server.server_address[1]
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/chat", body=b"{}", headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            body = json.loads(response.read().decode())
            conn.close()
        finally:
            stop(server, thread)
        self.assertEqual(response.status, 400)
        self.assertIn("Пустой", body["error"])

    def test_status_names_cancel_policy(self):
        server, thread = serve(AppClient(None))
        port = server.server_address[1]
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/status")
            response = conn.getresponse()
            body = json.loads(response.read().decode())
            conn.close()
        finally:
            stop(server, thread)
        self.assertEqual(body["policy"], "cancel_and_replace")

    def test_replace_and_stop_and_missing_in_collect(self):
        server, thread = serve(AppClient(None))
        try:
            runs = collect(server.server_address[1], "qwen2.5:0.5b", probe_unreachable=True)
        finally:
            stop(server, thread)
        self.assertEqual(runs["mode"], "live")
        self.assertEqual(runs["ollama_version"], "9.9.9-test")
        by_id = {item["id"]: item for item in runs["phases"]}
        self.assertEqual(by_id["stream"]["text"], "Париж")
        self.assertIn("loading", by_id["stream"]["phases_seen"])
        self.assertEqual(by_id["stream"]["eval_tokens_per_second"], 2.0)
        self.assertEqual(by_id["cancel_replace"]["first_end"], "cancelled")
        self.assertEqual(by_id["cancel_replace"]["first_reason"], "replaced")
        self.assertTrue(by_id["cancel_replace"]["first_saw_token"])
        self.assertEqual(by_id["cancel_replace"]["second_text"], "Синий")
        self.assertEqual(by_id["cancel_button"]["reason"], "user")
        self.assertEqual(by_id["cancel_button"]["end"], "cancelled")
        self.assertEqual(by_id["missing_model"]["kind"], "model_missing")
        self.assertEqual(by_id["unreachable"]["kind"], "unreachable")
        self.assertNotIn("eval_tokens_per_second", by_id["unreachable"])
        report = render_report(runs)
        self.assertIn("2,00 ток/с", report)
        self.assertIn("отменяет текущую генерацию", report)

    def test_client_close_aborts_generation(self):
        client = HoldClient()
        server, thread = serve(client)
        port = server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            body = json.dumps({"prompt": "долго", "model": "qwen2.5:0.5b"}).encode()
            conn.request("POST", "/api/chat", body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            self.assertTrue(client.started.wait(2))
            # У ответа Connection: close, сокет живёт у response, не у conn.
            response.close()
            self.assertTrue(client.closed.wait(2), "закрытие страницы не оборвало генерацию")
        finally:
            from app import STATE

            if STATE is not None:
                STATE.session.cancel_active("user")
            try:
                conn.close()
            except Exception:
                pass
            stop(server, thread)


class SlowStub(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0") or 0)
        self.server.bodies.append(self.rfile.read(length))
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b'{"message":{"role":"assistant","content":"a"},"done":false}\n')
        self.wfile.flush()
        self.server.sent.set()
        while not self.server.release.is_set():
            time.sleep(0.05)


class TransportAbortTests(unittest.TestCase):
    def test_close_unblocks_readline(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), SlowStub)
        server.sent = threading.Event()
        server.release = threading.Event()
        server.bodies = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_address[1]
        client = OllamaClient(f"http://127.0.0.1:{port}", timeout=5)
        cancel = threading.Event()
        holder = {}
        events = []

        def run():
            events.extend(
                client.chat_stream(
                    "qwen2.5:0.5b",
                    [{"role": "user", "content": "долго"}],
                    cancel,
                    on_transport=lambda transport: holder.setdefault("transport", transport),
                )
            )

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        try:
            self.assertTrue(server.sent.wait(3))
            self.assertIn(b'"stream": true', server.bodies[0])
            deadline = time.time() + 3
            while not events and time.time() < deadline:
                time.sleep(0.01)
            self.assertTrue(events, "первый кусок не дошёл до клиента")
            cancel.set()
            holder["transport"].close()
            worker.join(3)
            self.assertFalse(worker.is_alive(), "обрыв сокета не остановил чтение")
            self.assertEqual(events[-1]["type"], "cancelled")
        finally:
            server.release.set()
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


class WindowsSocketTests(unittest.TestCase):
    def test_select_fallback_sees_close_without_poll(self):
        left, right = socket.socketpair()
        saved = app_module.select.poll
        try:
            app_module.select.poll = None
            self.assertEqual(wait_client_socket(left, 0.2), "open")
            right.close()
            self.assertEqual(wait_client_socket(left, 1.0), "closed")
        finally:
            app_module.select.poll = saved
            left.close()
            try:
                right.close()
            except OSError:
                pass

    def test_poll_path_still_sees_close(self):
        left, right = socket.socketpair()
        try:
            right.close()
            self.assertEqual(wait_client_socket(left, 1.0), "closed")
        finally:
            left.close()


class MachineTests(unittest.TestCase):
    def test_linux_cpuinfo(self):
        text = "processor\t: 0\nmodel name\t: Intel(R) Xeon(R) Processor\n"
        self.assertEqual(_cpu_from_cpuinfo(text), "Intel(R) Xeon(R) Processor")

    def test_windows_cim_name_beats_wmic(self):
        def run(command):
            if command[0] == "powershell":
                return "Intel(R) Core(TM) Ultra 5 125H\r\n"
            return "Name=other\r\n"

        self.assertEqual(_windows_cpu_name(run), "Intel(R) Core(TM) Ultra 5 125H")

    def test_windows_wmic_and_utf16(self):
        raw = "Name=Intel(R) Core(TM) Ultra 5 125H\r\n".encode("utf-16")
        text = _decode_command(raw)
        self.assertEqual(_cpu_from_wmic(text), "Intel(R) Core(TM) Ultra 5 125H")
        self.assertEqual(_cpu_from_cim("Intel(R) Core(TM) Ultra 5 125H\n"), "Intel(R) Core(TM) Ultra 5 125H")

    def test_windows_cpu_falls_back_when_cim_is_empty(self):
        def run(command):
            if command[0] == "powershell":
                return ""
            return "Name=Intel(R) Core(TM) Ultra 5 125H\n"

        self.assertEqual(_windows_cpu_name(run), "Intel(R) Core(TM) Ultra 5 125H")

    def test_meminfo_parser(self):
        parsed = _mem_from_meminfo("MemTotal:       1024 kB\nMemAvailable:    512 kB\n")
        self.assertEqual(parsed["mem_total_bytes"], 1024 * 1024)
        self.assertEqual(parsed["mem_available_bytes"], 512 * 1024)


class ReportTests(unittest.TestCase):
    def test_dry_report_has_no_made_up_speed(self):
        text = render_report(
            {
                "day": 27,
                "mode": "dry",
                "dry_reason": "Ollama не отвечает на http://127.0.0.1:11434. Живые токены не снимались.",
                "policy": "cancel_and_replace",
                "host": "http://127.0.0.1:11434",
                "model": "qwen2.5:0.5b",
                "phases": [
                    {
                        "id": "health",
                        "ok": False,
                        "reachable": False,
                        "kind": "unreachable",
                        "wall_seconds": 0.01,
                    }
                ],
            }
        )
        self.assertIn("сухой", text)
        self.assertIn("отменяет текущую генерацию", text)
        self.assertNotIn("ток/с", text)
        self.assertNotIn("77,62", text)
        self.assertIn("python app.py", text)

    def test_live_report_uses_only_given_numbers(self):
        text = render_report(
            {
                "day": 27,
                "mode": "live",
                "policy": "cancel_and_replace",
                "host": "http://127.0.0.1:11434",
                "model": "qwen2.5:0.5b",
                "ollama_version": "0.0.0-test",
                "started_at": "2026-12-08T12:00:00+00:00",
                "finished_at": "2026-12-08T12:01:00+00:00",
                "phases": [
                    {
                        "id": "stream",
                        "text": "Париж",
                        "chunk_count": 2,
                        "wall_seconds": 0.4,
                        "time_to_first_token_seconds": 0.2,
                        "load_seconds": 0.1,
                        "eval_count": 2,
                        "eval_tokens_per_second": 10.5,
                        "end": "done",
                        "phases_seen": ["checking", "loading", "generating", "done"],
                    }
                ],
            }
        )
        self.assertIn("10,50 ток/с", text)
        self.assertIn("Париж", text)
        self.assertIn("живой", text)
        self.assertIn("другом компьютере", text)
        self.assertNotIn("77,62", text)
        self.assertNotIn("тот же, что в дне 26", text)

    def test_author_windows_pc_is_not_called_another_computer(self):
        runs = json.loads((Path(__file__).resolve().parent / "runs.json").read_text(encoding="utf-8"))
        text = render_report(runs)
        saved = (Path(__file__).resolve().parent / "report.md").read_text(encoding="utf-8")
        self.assertEqual(text, saved)
        self.assertIn("Intel(R) Core(TM) Ultra 5 125H", text)
        self.assertIn("тот же, что в дне 26", text)
        self.assertIn("143,53 ток/с", text)
        self.assertNotIn("другом компьютере", text)


def _ollama_reachable() -> bool:
    try:
        return bool(OllamaClient().health("qwen2.5:0.5b").get("reachable"))
    except Exception:
        return False


@unittest.skipUnless(_ollama_reachable(), "Ollama не запущена")
class LiveOllamaTests(unittest.TestCase):
    def test_missing_model_on_real_server(self):
        client = OllamaClient()
        events = list(
            client.chat_stream(
                "day27-no-such-model",
                [{"role": "user", "content": "ping"}],
                threading.Event(),
                options={"temperature": 0, "num_predict": 8},
            )
        )
        self.assertTrue(events)
        self.assertEqual(events[-1]["kind"], "model_missing")


if __name__ == "__main__":
    unittest.main()
