"""Потоковый вызов Ollama поверх LocalChat дня 28.

options, схема и keep_alive совпадают с LocalChat._once. Отличие одно:
stream=true, чтобы поймать первый непустой кусок текста.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any

from bridge import load_day28

_DAY28 = load_day28()
LocalChat = _DAY28["ollama"].LocalChat
Generation = _DAY28["ollama"].Generation


def fold_stream_objects(chunks: list[tuple[float, dict]]) -> dict[str, Any]:
    from metrics import fold_stream_objects as fold

    return fold(chunks)


class MeasuringChat(LocalChat):
    """LocalChat дня 28, который ещё пишет след: ttft, ток/с, пик RSS, size из /api/ps."""

    def __init__(
        self,
        model: str,
        *,
        host: str,
        num_ctx: int,
        timeout: float | None = None,
        transport: Any = None,
        read_rss: Any = None,
        read_available: Any = None,
        read_ps: Any = None,
    ) -> None:
        kwargs: dict[str, Any] = {"host": host, "num_ctx": num_ctx, "transport": transport}
        if timeout is not None:
            kwargs["timeout"] = timeout
        super().__init__(model, **kwargs)
        self.read_rss = read_rss
        self.read_available = read_available
        self.read_ps = read_ps
        self.traces: list[dict[str, Any]] = []

    def _once(self, messages: list[dict[str, str]], *, schema: dict | None, json_mode: bool) -> Generation:
        settings = _DAY28["settings"]
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "keep_alive": settings.KEEP_ALIVE,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
                "temperature": self.temperature,
                "seed": settings.SEED,
            },
        }
        format_mode = "text"
        if schema is not None:
            payload["format"] = schema
            format_mode = "schema"
        elif json_mode:
            payload["format"] = "json"
            format_mode = "json"

        measure = _DAY28["bridge"].load_day26()["measure"]
        sampler = None
        if self.read_rss is not None:
            sampler = measure.MemorySampler(
                self.read_rss,
                self.read_available or (lambda: None),
                interval=0.2,
            )
            sampler.start()
        started = time.perf_counter()
        status = 0
        folded: dict[str, Any] = {"content": "", "ttft_sec": None, "final": {}}
        error_text = ""
        try:
            status, folded = self._read(payload, started)
            final = folded.get("final") if isinstance(folded.get("final"), dict) else {}
            error_text = str(final.get("error") or "")
            if status == 0 or status >= 400 or error_text:
                detail = error_text or "пустая ошибка"
                raise RuntimeError(f"Ollama: HTTP {status}: {detail}")
        finally:
            memory = {"peak_rss_bytes": 0, "samples": 0}
            if sampler is not None:
                memory = sampler.stop()
            ps_size = None
            realized = None
            if self.read_ps is not None:
                try:
                    ps_body = self.read_ps() or {}
                except Exception:
                    ps_body = {}
                if isinstance(ps_body, dict):
                    ps_size = ps_body.get("size")
                    realized = ps_body.get("context_length")
            parsed = measure.parse_generate_response(folded.get("final") if isinstance(folded.get("final"), dict) else {})
            peak = memory.get("peak_rss_bytes")
            if not isinstance(peak, int) or peak <= 0:
                peak = None
            speed = parsed.get("eval_tokens_per_second")
            if speed is None:
                from metrics import tokens_per_second

                speed = tokens_per_second(parsed.get("eval_count"), parsed.get("eval_duration_ns"))
            self.traces.append(
                {
                    "ttft_sec": folded.get("ttft_sec"),
                    "eval_count": parsed.get("eval_count"),
                    "eval_duration_ns": parsed.get("eval_duration_ns"),
                    "tokens_per_second": speed,
                    "prompt_eval_count": parsed.get("prompt_eval_count"),
                    "prompt_eval_duration_ns": parsed.get("prompt_eval_duration_ns"),
                    "load_seconds": parsed.get("load_seconds"),
                    "peak_rss_bytes": peak,
                    "ps_size_bytes": ps_size if isinstance(ps_size, int) and ps_size > 0 else None,
                    "realized_num_ctx": realized if isinstance(realized, int) and realized > 0 else None,
                    "error": error_text,
                }
            )
        final = folded.get("final") if isinstance(folded.get("final"), dict) else {}
        parsed = measure.parse_generate_response(final)
        return Generation(
            content=str(folded.get("content") or "").strip(),
            prompt_eval_count=parsed.get("prompt_eval_count"),
            eval_count=parsed.get("eval_count"),
            latency_sec=time.perf_counter() - started,
            model=self.model,
            backend=self.backend,
            num_ctx=self.num_ctx,
            format_mode=format_mode,
            done_reason=str(parsed.get("done_reason") or ""),
            load_seconds=parsed.get("load_seconds"),
        )

    def _read(self, payload: dict[str, Any], started: float) -> tuple[int, dict[str, Any]]:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.host + "/api/chat",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return int(response.status), _collect(response, started)
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            try:
                obj = json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                obj = {"error": raw.strip() or f"HTTP {error.code}"}
            if not isinstance(obj, dict):
                obj = {"error": raw.strip() or f"HTTP {error.code}"}
            if not obj.get("error"):
                obj["error"] = raw.strip() or f"HTTP {error.code}"
            folded = fold_stream_objects([(time.perf_counter() - started, obj)])
            return int(error.code), folded
        except TimeoutError as error:
            return 0, {"content": "", "ttft_sec": None, "final": {"error": f"timeout: {error}"}}
        except urllib.error.URLError as error:
            reason = error.reason
            if isinstance(reason, TimeoutError):
                return 0, {"content": "", "ttft_sec": None, "final": {"error": f"timeout: {reason}"}}
            return 0, {"content": "", "ttft_sec": None, "final": {"error": f"unreachable: {reason}"}}


def _collect(response: Any, started: float) -> dict[str, Any]:
    chunks: list[tuple[float, dict]] = []
    while True:
        raw = response.readline()
        if not raw:
            break
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            chunks.append((time.perf_counter() - started, obj))
    return fold_stream_objects(chunks)
