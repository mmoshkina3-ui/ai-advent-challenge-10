"""Локальная генерация через Ollama /api/chat. Облачный хост сюда не зашит.

HTTP-транспорт берётся из day26/client.py. Разбор prompt_eval_count - из day26/measure.py.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import bridge
from schema import ANSWER_SCHEMA
from settings import (
    DEFAULT_HOST,
    DEFAULT_MODEL,
    FALLBACK_NUM_CTX,
    KEEP_ALIVE,
    NUM_PREDICT,
    REQUEST_TIMEOUT,
    SEED,
    TEMPERATURE,
)


@dataclass
class Generation:
    content: str
    prompt_eval_count: int | None
    eval_count: int | None
    latency_sec: float
    model: str
    backend: str
    num_ctx: int | None
    format_mode: str
    done_reason: str = ""
    load_seconds: float | None = None
    error: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "prompt_eval_count": self.prompt_eval_count,
            "eval_count": self.eval_count,
            "latency_sec": round(self.latency_sec, 4),
            "model": self.model,
            "backend": self.backend,
            "num_ctx": self.num_ctx,
            "format_mode": self.format_mode,
            "done_reason": self.done_reason,
            "load_seconds": None if self.load_seconds is None else round(self.load_seconds, 4),
            "error": self.error,
        }


class LocalChat:
    """Один и тот же клиент для ответа, переформулировки и сжатия. Ключ не читается."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        host: str = DEFAULT_HOST,
        num_ctx: int = FALLBACK_NUM_CTX,
        num_predict: int = NUM_PREDICT,
        timeout: float = REQUEST_TIMEOUT,
        temperature: float = TEMPERATURE,
        transport: Any = None,
    ) -> None:
        self.model = model
        self.host = host
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.timeout = timeout
        self.temperature = temperature
        self.backend = "ollama"
        self.schema_supported = True
        if transport is not None:
            self.transport = transport
        else:
            client_cls = bridge.load_day26()["client"].OllamaClient
            measure = bridge.load_day26()["measure"]
            self.transport = client_cls(measure.normalize_host(host))

    def complete(self, messages: list[dict[str, str]], *, schema: dict | None = ANSWER_SCHEMA, json_mode: bool = True) -> Generation:
        use_schema = schema if self.schema_supported else None
        try:
            return self._once(messages, schema=use_schema, json_mode=json_mode)
        except RuntimeError as error:
            text = str(error)
            if use_schema is not None and "HTTP 400" in text:
                self.schema_supported = False
                return self._once(messages, schema=None, json_mode=json_mode)
            raise

    def _once(self, messages: list[dict[str, str]], *, schema: dict | None, json_mode: bool) -> Generation:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "keep_alive": KEEP_ALIVE,
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
                "temperature": self.temperature,
                "seed": SEED,
            },
        }
        format_mode = "text"
        if schema is not None:
            payload["format"] = schema
            format_mode = "schema"
        elif json_mode:
            payload["format"] = "json"
            format_mode = "json"
        started = time.perf_counter()
        status, body = self.transport.post_json("/api/chat", payload, self.timeout)
        latency = time.perf_counter() - started
        if not isinstance(body, dict):
            body = {"error": "ответ Ollama не объект"}
        parsed = bridge.load_day26()["measure"].parse_generate_response(body)
        message = body.get("message") if isinstance(body.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), str) else ""
        if not content and isinstance(parsed.get("answer"), str):
            content = parsed["answer"]
        error = str(parsed.get("error") or "")
        if status == 0 or (isinstance(status, int) and status >= 400) or error:
            detail = error or "пустая ошибка"
            raise RuntimeError(f"Ollama: HTTP {status}: {detail}")
        return Generation(
            content=content.strip(),
            prompt_eval_count=parsed.get("prompt_eval_count"),
            eval_count=parsed.get("eval_count"),
            latency_sec=latency,
            model=self.model,
            backend=self.backend,
            num_ctx=self.num_ctx,
            format_mode=format_mode,
            done_reason=str(parsed.get("done_reason") or ""),
            load_seconds=parsed.get("load_seconds"),
        )


def resolve_num_ctx(transport: Any, model: str, explicit: int | None) -> tuple[int, str]:
    """Число окна, с которым сравнивается prompt_eval_count. Источник пишется в отчёт."""
    if isinstance(explicit, int) and explicit > 0:
        return explicit, "env"
    try:
        status, body = transport.show(model)
    except Exception as error:  # noqa: BLE001 - карточка модели не должна ронять разбор
        return FALLBACK_NUM_CTX, f"fallback:{error}"
    if status != 200 or not isinstance(body, dict):
        return FALLBACK_NUM_CTX, "fallback"
    length = bridge.load_day26()["measure"].context_length_from_show(body)
    if isinstance(length, int) and length > 0:
        return length, "model_info"
    return FALLBACK_NUM_CTX, "fallback"


def ollama_reachable(transport: Any) -> tuple[bool, str]:
    try:
        status, body = transport.version()
    except Exception as error:  # noqa: BLE001
        return False, str(error)
    if status != 200:
        error = ""
        if isinstance(body, dict):
            error = str(body.get("error") or "")
        return False, error or f"HTTP {status}"
    version = ""
    if isinstance(body, dict) and isinstance(body.get("version"), str):
        version = body["version"]
    return True, version


def model_present(transport: Any, model: str) -> tuple[bool, list[str]]:
    status, body = transport.tags()
    names: list[str] = []
    if status == 200 and isinstance(body, dict):
        for item in body.get("models") or []:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
    return model in names, names
