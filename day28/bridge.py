"""Импорт дней 23, 24 и 26 без правки их файлов и без копирования модулей.

Как day24/search.py: на время импорта чужие имена убираются из sys.modules,
чтобы свой settings.py не подменил чужой. После импорта ссылки остаются
у вызывающего кода, а sys.modules возвращается как был.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import Any, Iterator

import paths

_CORE: dict[str, Any] | None = None
_SEARCH: Any = None
_LEXICAL: Any = None
_REWRITE: Any = None
_DAY24_AGENT: Any = None
_DAY26: dict[str, Any] | None = None

# Имена, которыми дни 21–24 перекрывают друг друга и день 28.
_SHADOW = (
    "paths",
    "settings",
    "agent",
    "eval",
    "questions",
    "cite",
    "parse",
    "refuse",
    "support",
    "search",
    "clock",
    "check_cite",
    "check_rag",
    "hits",
    "fuse",
    "lexical",
    "rerank",
    "rewrite",
    "retrieve",
    "store",
    "embeddings",
    "chunking",
    "documents",
    "quality",
    "client",
    "measure",
    "prompts",
    "bench",
    "report",
)


@contextmanager
def _isolated(front: list[str]) -> Iterator[None]:
    saved = {name: sys.modules[name] for name in _SHADOW if name in sys.modules}
    saved_path = list(sys.path)
    try:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        unique: list[str] = []
        for item in front:
            if item not in unique:
                unique.append(item)
        sys.path = unique + [item for item in saved_path if item not in unique]
        yield
    finally:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
        sys.path[:] = saved_path


def load_core() -> dict[str, Any]:
    """Вопросы, оценка, цитаты и настройки дня 24. Сеть и индекс не нужны."""
    global _CORE
    if _CORE is not None:
        return _CORE
    front = [str(paths.DAY24), str(paths.DAY21)]
    with _isolated(front):
        import cite
        import clock
        import eval as day24_eval
        import parse
        import questions
        import refuse
        import settings as day24_settings
        import support

        _CORE = {
            "cite": cite,
            "clock": clock,
            "eval": day24_eval,
            "parse": parse,
            "questions": questions,
            "refuse": refuse,
            "settings": day24_settings,
            "support": support,
        }
    return _CORE


def load_lexical() -> Any:
    """Токенайзер дня 23: идентификаторы для отбора предложений, без модели."""
    global _LEXICAL
    if _LEXICAL is not None:
        return _LEXICAL
    front = [str(paths.DAY23), str(paths.DAY21)]
    with _isolated(front):
        import lexical

        _LEXICAL = lexical
    return _LEXICAL


def load_rewrite() -> Any:
    """day23/rewrite.py: сборка промпта и разбор строки. Сам HTTP не делает."""
    global _REWRITE
    if _REWRITE is not None:
        return _REWRITE
    front = [str(paths.DAY23), str(paths.DAY21)]
    with _isolated(front):
        import rewrite

        _REWRITE = rewrite
    return _REWRITE


def load_search() -> Any:
    """day24/search.py: индекс дня 21 и ретривер дня 23."""
    global _SEARCH
    if _SEARCH is not None:
        return _SEARCH
    front = [str(paths.DAY24), str(paths.DAY21)]
    with _isolated(front):
        import search

        _SEARCH = search
    return _SEARCH


def load_day24_agent() -> Any:
    """Облачный ChatClient дня 24. Вызывается только в режиме сравнения."""
    global _DAY24_AGENT
    if _DAY24_AGENT is not None:
        return _DAY24_AGENT
    front = [str(paths.DAY24), str(paths.DAY21), str(paths.DAY23)]
    with _isolated(front):
        import agent as day24_agent

        _DAY24_AGENT = day24_agent
    return _DAY24_AGENT


def load_day26() -> dict[str, Any]:
    """HTTP-клиент Ollama и разбор prompt_eval_count из дня 26."""
    global _DAY26
    if _DAY26 is not None:
        return _DAY26
    front = [str(paths.DAY26)]
    with _isolated(front):
        import client as day26_client
        import measure as day26_measure

        _DAY26 = {"client": day26_client, "measure": day26_measure}
    return _DAY26
