"""Облачный deepseek-flash только для сравнения. Локальный агент этот модуль не импортирует.

Клиент - ChatClient дня 24: тот же URL, модель и json_object. Свой HTTP тут не пишем.
"""

from __future__ import annotations

import time
from typing import Any

import bridge
from ollama import Generation
from settings import CLOUD_MODEL


class CloudChat:
    def __init__(self, api_key: str, model: str = CLOUD_MODEL) -> None:
        if not api_key or api_key == "сюда_ключ":
            raise RuntimeError("Для сравнения нужен DEEPSEEK_API_KEY. Локальный прогон его не требует.")
        agent = bridge.load_day24_agent()
        self.model = model
        self.backend = "deepseek"
        self.num_ctx = None
        self.inner = agent.ChatClient(api_key, model, json_object=True)
        self.schema_supported = False

    def complete(self, messages: list[dict[str, str]], *, schema: dict | None = None, json_mode: bool = True) -> Generation:
        del schema, json_mode
        self.inner.json_object = True
        started = time.perf_counter()
        content = self.inner.complete(messages)
        latency = time.perf_counter() - started
        return Generation(
            content=content,
            prompt_eval_count=None,
            eval_count=None,
            latency_sec=latency,
            model=self.model,
            backend=self.backend,
            num_ctx=None,
            format_mode="json_object",
        )


def load_cloud_key() -> tuple[str, str]:
    """Ключ читается только когда сравнение явно включено."""
    agent = bridge.load_day24_agent()
    return agent.load_settings()
