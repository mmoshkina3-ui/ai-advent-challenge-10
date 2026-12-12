"""Вызовы Ollama и DeepSeek. Ключ остаётся в облачном клиенте и в ответ не кладётся."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from paths import DAY02, ROOT
from settings import (
    CLOUD_HOST,
    CLOUD_MAX_TOKENS,
    CLOUD_MODEL,
    CLOUD_PORT,
    CLOUD_TIMEOUT,
    CLOUD_URL,
    DEFAULT_HOST,
    DEFAULT_MODEL,
    DEFAULT_NUM_CTX,
    LOCAL_TIMEOUT,
    NUM_PREDICT,
    SEED,
    TEMPERATURE,
)

Opener = Callable[..., Any]

ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "unknown": {"type": "boolean"},
        "sources": {"type": "array"},
        "quotes": {"type": "array"},
    },
    "required": ["answer", "unknown", "sources", "quotes"],
}


@dataclass
class Generation:
    content: str
    prompt_eval_count: int | None = None
    eval_count: int | None = None
    latency_sec: float = 0.0
    model: str = ""
    backend: str = ""
    done_reason: str = ""
    usage: dict[str, Any] | None = None
    error: str = ""
    sent: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "content": self.content,
            "prompt_eval_count": self.prompt_eval_count,
            "eval_count": self.eval_count,
            "latency_sec": round(self.latency_sec, 4),
            "model": self.model,
            "backend": self.backend,
            "done_reason": self.done_reason,
            "usage": self.usage or {},
            "error": self.error,
            "sent": self.sent,
        }


def scrub(text: str, secret: str) -> str:
    if not secret or not text:
        return text or ""
    cleaned = text.replace(secret, "[ключ скрыт]")
    bearer = f"Bearer {secret}"
    if bearer in cleaned:
        cleaned = cleaned.replace(bearer, "Bearer [ключ скрыт]")
    return cleaned


def load_env_file(path: Any) -> dict[str, str]:
    env: dict[str, str] = {}
    if not path.is_file():
        return env
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        env[name.strip()] = value.strip().strip('"').strip("'")
    return env


def load_cloud_key() -> str:
    """Ключ с диска. Пустая строка, если его нет. В страницу это значение не попадает."""
    found: dict[str, str] = {}
    for path in (ROOT / ".env", DAY02 / ".env"):
        for name, value in load_env_file(path).items():
            found.setdefault(name, value)
    key = found.get("DEEPSEEK_API_KEY", "")
    if not key or key == "сюда_ключ":
        return ""
    return key


def cloud_reachable(host: str = CLOUD_HOST, port: int = CLOUD_PORT, timeout: float = 3.0) -> bool:
    """TCP до адреса провайдера. Ключ при проверке не отправляется."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _urlopen(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)


def ollama_version(host: str = DEFAULT_HOST, opener: Opener | None = None, timeout: float = 5.0) -> tuple[bool, str]:
    url = host.rstrip("/") + "/api/version"
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(url, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001 - живой скрипт должен назвать причину, не падать
        return False, str(error)
    if isinstance(body, dict) and isinstance(body.get("version"), str):
        return True, body["version"]
    return False, "в ответе нет версии"


def ollama_models(host: str = DEFAULT_HOST, opener: Opener | None = None, timeout: float = 10.0) -> tuple[bool, list[str], str]:
    url = host.rstrip("/") + "/api/tags"
    open_url = opener or urllib.request.urlopen
    try:
        with open_url(url, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except Exception as error:  # noqa: BLE001
        return False, [], str(error)
    names: list[str] = []
    if isinstance(body, dict):
        for item in body.get("models") or []:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                names.append(item["name"])
    return True, names, ""


def model_ready(host: str, model: str, opener: Opener | None = None) -> tuple[bool, str]:
    ok, version = ollama_version(host, opener=opener)
    if not ok:
        return False, f"Ollama не отвечает на {host}. Причина: {version}"
    listed, names, error = ollama_models(host, opener=opener)
    if not listed:
        return False, f"Список моделей не прочитался: {error}"
    if model not in names:
        shown = ", ".join(names) if names else "список пуст"
        return False, f"В Ollama нет модели {model}. Сейчас есть: {shown}."
    return True, version


class LocalClient:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        host: str = DEFAULT_HOST,
        num_ctx: int = DEFAULT_NUM_CTX,
        num_predict: int = NUM_PREDICT,
        timeout: float = LOCAL_TIMEOUT,
        opener: Opener | None = None,
    ) -> None:
        self.model = model
        self.host = host.rstrip("/")
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.timeout = timeout
        self.backend = "ollama"
        self.opener = opener or _urlopen

    def complete(self, messages: list[dict[str, str]]) -> Generation:
        generated = self._once(messages, schema=True)
        # Часть сборок Ollama отвечает 400 на JSON Schema в format. Повторяем как json.
        if generated.error and "HTTP 400" in generated.error:
            return self._once(messages, schema=False)
        return generated

    def _once(self, messages: list[dict[str, str]], *, schema: bool) -> Generation:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "format": ANSWER_SCHEMA if schema else "json",
            "keep_alive": "30m",
            "options": {
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
                "temperature": TEMPERATURE,
                "seed": SEED,
            },
        }
        request = urllib.request.Request(
            self.host + "/api/chat",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        started = time.perf_counter()
        try:
            with self.opener(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")[:300]
            return Generation(
                content="",
                latency_sec=time.perf_counter() - started,
                model=self.model,
                backend=self.backend,
                error=f"HTTP {error.code}: {detail}",
                sent=False,
            )
        except Exception as error:  # noqa: BLE001
            return Generation(
                content="",
                latency_sec=time.perf_counter() - started,
                model=self.model,
                backend=self.backend,
                error=str(error),
                sent=False,
            )
        latency = time.perf_counter() - started
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {}
        message = body.get("message") if isinstance(body, dict) else None
        content = ""
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            content = message["content"]
        return Generation(
            content=content.strip(),
            prompt_eval_count=_int_or_none(body.get("prompt_eval_count") if isinstance(body, dict) else None),
            eval_count=_int_or_none(body.get("eval_count") if isinstance(body, dict) else None),
            latency_sec=latency,
            model=self.model,
            backend=self.backend,
            done_reason=str(body.get("done_reason") or "") if isinstance(body, dict) else "",
            sent=False,
        )


class CloudClient:
    """Запрос в DeepSeek с сервера. Ключ уходит только в заголовке Authorization."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = CLOUD_MODEL,
        url: str = CLOUD_URL,
        timeout: float = CLOUD_TIMEOUT,
        opener: Opener | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.url = url
        self.timeout = timeout
        self.backend = "deepseek"
        self.opener = opener or _urlopen

    def complete(self, messages: list[dict[str, str]]) -> Generation:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": TEMPERATURE,
            "max_tokens": CLOUD_MAX_TOKENS,
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        started = time.perf_counter()
        sent = False
        try:
            with self.opener(request, timeout=self.timeout) as response:
                sent = True
                raw = response.read().decode("utf-8")
            status_error = ""
        except urllib.error.HTTPError as error:
            sent = True
            detail = error.read().decode("utf-8", errors="replace")[:400]
            status_error = scrub(f"HTTP {error.code}: {detail}", self.api_key)
            raw = ""
        except Exception as error:  # noqa: BLE001
            return Generation(
                content="",
                latency_sec=time.perf_counter() - started,
                model=self.model,
                backend=self.backend,
                error=scrub(str(error), self.api_key),
                sent=False,
            )
        latency = time.perf_counter() - started
        if status_error:
            return Generation(
                content="",
                latency_sec=latency,
                model=self.model,
                backend=self.backend,
                error=status_error,
                sent=True,
            )
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = {}
        choice = (body.get("choices") or [{}])[0] if isinstance(body, dict) else {}
        message = choice.get("message") if isinstance(choice, dict) else {}
        content = ""
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            content = message["content"]
        usage = body.get("usage") if isinstance(body, dict) and isinstance(body.get("usage"), dict) else {}
        finish = str(choice.get("finish_reason") or "") if isinstance(choice, dict) else ""
        return Generation(
            content=scrub(content.strip(), self.api_key),
            latency_sec=latency,
            model=self.model,
            backend=self.backend,
            done_reason=finish,
            usage=usage,
            sent=sent,
        )


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    return None


def env_model() -> str:
    return (os.environ.get("OLLAMA_MODEL") or "").strip() or DEFAULT_MODEL


def env_host() -> str:
    return (os.environ.get("OLLAMA_HOST") or "").strip() or DEFAULT_HOST


def env_num_ctx() -> int:
    raw = (os.environ.get("OLLAMA_NUM_CTX") or "").strip()
    if not raw:
        return DEFAULT_NUM_CTX
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_NUM_CTX
    return value if value > 0 else DEFAULT_NUM_CTX
