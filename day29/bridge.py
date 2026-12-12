"""Импорт дня 28 без правки его файлов и без копирования модулей.

На время импорта одноимённые модули убираются из sys.modules, затем
возвращаются. Объекты дня 28 остаются в кэше и дальше живут своими ссылками.
"""

from __future__ import annotations

import sys
from typing import Any

import paths

_DAY28: dict[str, Any] | None = None

# Имена, которыми день 28 и день 29 перекрывают друг друга.
_SHADOW = (
    "paths",
    "settings",
    "agent",
    "prompts",
    "report",
    "schema",
    "score",
    "ollama",
    "bridge",
    "context",
    "cloud",
    "check_local",
    "eval",
    "questions",
    "cite",
    "parse",
    "refuse",
    "support",
    "search",
    "clock",
    "client",
    "measure",
    "bench",
    "metrics",
    "choice",
    "runner",
    "chat",
    "hits",
    "fuse",
    "lexical",
    "rerank",
    "rewrite",
    "retrieve",
    "store",
    "embeddings",
)


def load_day28() -> dict[str, Any]:
    """Модули локального RAG дня 28: агент, Ollama, оценка, схема, промпт."""
    global _DAY28
    if _DAY28 is not None:
        return _DAY28
    front = [str(paths.DAY28)]
    saved = {name: sys.modules[name] for name in _SHADOW if name in sys.modules}
    saved_path = list(sys.path)
    try:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        sys.path = front + [item for item in saved_path if item not in front]
        import agent
        import bridge as day28_bridge
        import context
        import ollama
        import prompts
        import schema
        import score
        import settings as day28_settings

        _DAY28 = {
            "agent": agent,
            "bridge": day28_bridge,
            "context": context,
            "ollama": ollama,
            "prompts": prompts,
            "schema": schema,
            "score": score,
            "settings": day28_settings,
        }
    finally:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
        sys.path[:] = saved_path
    return _DAY28
