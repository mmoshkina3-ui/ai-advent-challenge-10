"""HTTP-клиент локальной Ollama. Ключ не нужен: сервер на 127.0.0.1."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

from measure import normalize_host, parse_generate_response


class OllamaClient:
    def __init__(self, host: str = "http://127.0.0.1:11434"):
        self.host = normalize_host(host)

    def get_json(self, path: str, timeout: float = 30) -> tuple[int, dict]:
        return self._request(path, None, timeout)

    def post_json(self, path: str, payload: dict, timeout: float) -> tuple[int, dict]:
        return self._request(path, payload, timeout)

    def version(self, timeout: float = 5) -> tuple[int, dict]:
        return self.get_json("/api/version", timeout=timeout)

    def tags(self, timeout: float = 30) -> tuple[int, dict]:
        return self.get_json("/api/tags", timeout=timeout)

    def ps(self, timeout: float = 30) -> tuple[int, dict]:
        return self.get_json("/api/ps", timeout=timeout)

    def show(self, model: str, timeout: float = 60) -> tuple[int, dict]:
        return self.post_json("/api/show", {"model": model}, timeout=timeout)

    def unload(self, model: str, timeout: float = 60) -> tuple[int, dict]:
        return self.post_json("/api/generate", {"model": model, "keep_alive": 0, "stream": False}, timeout=timeout)

    def generate(
        self,
        model: str,
        prompt: str,
        *,
        num_ctx: int,
        num_predict: int,
        timeout: float,
        temperature: float = 0,
        seed: int = 1,
        keep_alive: str = "30m",
    ) -> dict:
        payload = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "keep_alive": keep_alive,
            "options": {
                "num_ctx": num_ctx,
                "num_predict": num_predict,
                "temperature": temperature,
                "seed": seed,
            },
        }
        started = time.perf_counter()
        status_code, body = self.post_json("/api/generate", payload, timeout=timeout)
        wall = time.perf_counter() - started
        parsed = parse_generate_response(body)
        parsed["http_status"] = status_code
        parsed["wall_seconds"] = wall
        parsed["status"] = _call_status(status_code, parsed.get("error") or "")
        return parsed

    def _request(self, path: str, payload: dict | None, timeout: float) -> tuple[int, dict]:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            self.host + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="GET" if payload is None else "POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
                return response.status, _decode_body(raw)
        except urllib.error.HTTPError as error:
            raw = error.read().decode("utf-8", errors="replace")
            body = _decode_body(raw)
            if not body.get("error"):
                body["error"] = raw.strip() or f"HTTP {error.code}"
            return error.code, body
        except TimeoutError as error:
            return 0, {"error": f"timeout: {error}"}
        except urllib.error.URLError as error:
            reason = error.reason
            if isinstance(reason, TimeoutError):
                return 0, {"error": f"timeout: {reason}"}
            return 0, {"error": f"unreachable: {reason}"}


def _decode_body(raw: str) -> dict:
    try:
        body = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {"error": raw.strip() or "ответ не JSON"}
    if isinstance(body, dict):
        return body
    return {"error": raw.strip() or "ответ не объект"}


def _call_status(status_code: int, error: str) -> str:
    lowered = error.lower()
    if lowered.startswith("timeout:") or "timed out" in lowered:
        return "timeout"
    if lowered.startswith("unreachable:"):
        return "unreachable"
    if error or (status_code and status_code >= 400) or status_code == 0:
        return "error"
    return "ok"
