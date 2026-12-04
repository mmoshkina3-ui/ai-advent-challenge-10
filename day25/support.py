"""Загрузка модулей дней 21–24 без копирования и без порчи sys.modules дня 25."""

from __future__ import annotations

import importlib.util
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import paths
from settings import DEFAULT_INDEX, DEFAULT_MODE

_DAY24_SHADOWS = (
    "paths",
    "settings",
    "hits",
    "fuse",
    "lexical",
    "rerank",
    "rewrite",
    "retrieve",
    "agent",
    "eval",
    "questions",
    "check_rag",
    "check_cite",
    "store",
    "embeddings",
    "chunking",
    "documents",
    "quality",
    "search",
    "parse",
    "cite",
    "refuse",
    "support",
    "clock",
)

_MODULES: dict[str, Any] | None = None
_DAY22_EVAL: Any | None = None


@contextmanager
def _day24_import_path() -> Iterator[None]:
    saved = {name: sys.modules[name] for name in _DAY24_SHADOWS if name in sys.modules}
    saved_path = list(sys.path)
    day24 = str(paths.DAY24)
    day23 = str(paths.DAY23)
    day21 = str(paths.DAY21)
    try:
        for name in _DAY24_SHADOWS:
            sys.modules.pop(name, None)
        sys.path = [day24, day23, day21] + [
            item for item in saved_path if item not in (day24, day23, day21)
        ]
        yield
    finally:
        sys.path[:] = saved_path
        for name in _DAY24_SHADOWS:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def load_day24() -> dict[str, Any]:
    global _MODULES
    if _MODULES is not None:
        return _MODULES
    with _day24_import_path():
        import agent as agent_mod
        import parse as parse_mod
        import refuse as refuse_mod
        import search as search_mod
    _MODULES = {
        "agent": agent_mod,
        "parse": parse_mod,
        "refuse": refuse_mod,
        "search": search_mod,
    }
    return _MODULES


def day24_agent() -> Any:
    return load_day24()["agent"]


def day24_parse() -> Any:
    return load_day24()["parse"]


def day24_refuse() -> Any:
    return load_day24()["refuse"]


def day24_search() -> Any:
    return load_day24()["search"]


def load_day22_eval() -> Any:
    global _DAY22_EVAL
    if _DAY22_EVAL is not None:
        return _DAY22_EVAL
    name = "day22_eval_for_day25"
    if name in sys.modules:
        _DAY22_EVAL = sys.modules[name]
        return _DAY22_EVAL
    location = paths.DAY22 / "eval.py"
    spec = importlib.util.spec_from_file_location(name, location)
    if spec is None or spec.loader is None:
        raise ImportError(f"Не удалось загрузить {location}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    _DAY22_EVAL = module
    return module


def load_env() -> None:
    for path in (
        paths.ROOT / ".env",
        paths.DAY24 / ".env",
        paths.DAY23 / ".env",
        paths.DAY22 / ".env",
        paths.REPO / "day02" / ".env",
        paths.DAY21 / ".env",
    ):
        if not path.exists():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def load_settings() -> tuple[str, str]:
    from settings import CHAT_MODEL

    load_env()
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key or api_key == "сюда_ключ":
        raise SystemExit(
            "Нет ключа. Задай DEEPSEEK_API_KEY в окружении или положи в "
            "day25/.env, day24/.env, day23/.env, day22/.env или day02/.env."
        )
    return api_key, os.environ.get("LLM_MODEL") or CHAT_MODEL


def resolve_index_name(strategy: str | None = None) -> str:
    chosen = (strategy or os.environ.get("DAY25_INDEX") or DEFAULT_INDEX).strip()
    if chosen not in ("fixed", "structural"):
        raise ValueError(f"Неизвестный индекс: {chosen}")
    return chosen


def load_index(strategy: str = DEFAULT_INDEX) -> Any:
    search = day24_search()
    return search.load_index(resolve_index_name(strategy))


def load_embedder() -> Any:
    search = day24_search()
    return search.load_embedder()


def open_retriever(
    *,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: Any = None,
    embedder: Any = None,
    config: Any = None,
) -> Any:
    search = day24_search()
    return search.open_retriever(
        strategy=resolve_index_name(strategy),
        mode=mode,
        index=index,
        embedder=embedder,
        config=config,
    )


def open_grounded_agent(
    *,
    api_key: str | None = None,
    model: str | None = None,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: Any = None,
    embedder: Any = None,
    retriever: Any = None,
    chat: Any = None,
) -> Any:
    agent_mod = day24_agent()
    if chat is not None:
        return agent_mod.GroundedAgent(
            chat,
            retriever=retriever,
            strategy=resolve_index_name(strategy),
            mode=mode,
        )
    return agent_mod.open_agent(
        api_key=api_key,
        model=model,
        strategy=resolve_index_name(strategy),
        mode=mode,
        index=index,
        embedder=embedder,
        retriever=retriever,
    )


def payload_for_print(payload: dict | None) -> dict:
    return day24_agent().payload_for_print(payload)


def sessions_dir() -> Path:
    paths.SESSIONS.mkdir(parents=True, exist_ok=True)
    return paths.SESSIONS
