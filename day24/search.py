"""Поиск дня 23 для grounded-RAG: индекс не пересобирается, модули дня 23 не копируются."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import paths
from embeddings import DEFAULT_CACHE, DEFAULT_MODEL, FastEmbedEmbedder
from store import ChunkIndex, index_path

from settings import DEFAULT_INDEX, DEFAULT_MODE

_DAY23_SHADOWS = (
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
    "store",
    "embeddings",
    "chunking",
    "documents",
    "quality",
)

_MODULES: dict[str, Any] | None = None


@contextmanager
def _day23_import_path() -> Iterator[None]:
    saved = {name: sys.modules[name] for name in _DAY23_SHADOWS if name in sys.modules}
    saved_path = list(sys.path)
    day23 = str(paths.DAY23)
    day21 = str(paths.DAY21)
    try:
        for name in _DAY23_SHADOWS:
            sys.modules.pop(name, None)
        sys.path = [day23, day21] + [item for item in saved_path if item not in (day23, day21)]
        yield
    finally:
        sys.path[:] = saved_path
        for name in ("paths", "settings", "agent", "eval", "questions"):
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def load_day23() -> dict[str, Any]:
    global _MODULES
    if _MODULES is not None:
        return _MODULES
    with _day23_import_path():
        import hits as hits_mod
        import retrieve as retrieve_mod
        import rewrite as rewrite_mod
    _MODULES = {
        "hits": hits_mod,
        "retrieve": retrieve_mod,
        "rewrite": rewrite_mod,
    }
    return _MODULES


def retrieve_module() -> Any:
    return load_day23()["retrieve"]


def hits_module() -> Any:
    return load_day23()["hits"]


def rewrite_module() -> Any:
    return load_day23()["rewrite"]


def load_env() -> None:
    for path in (
        paths.ROOT / ".env",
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


def resolve_index_path(strategy: str = DEFAULT_INDEX) -> Path:
    return index_path(strategy, directory=paths.DAY21 / "indexes")


def load_index(strategy: str = DEFAULT_INDEX) -> ChunkIndex:
    location = resolve_index_path(strategy)
    if not location.is_file():
        raise FileNotFoundError(
            f"Нет индекса {location}. Сначала собери его в day21: python check_index.py"
        )
    return ChunkIndex.load(location)


def load_embedder() -> FastEmbedEmbedder:
    load_env()
    cache = Path(os.environ.get("FASTEMBED_CACHE_PATH") or paths.DAY21 / ".cache" / "fastembed" or DEFAULT_CACHE)
    model = os.environ.get("EMBEDDING_MODEL") or DEFAULT_MODEL
    return FastEmbedEmbedder(model_name=model, cache_dir=cache)


def open_retriever(
    *,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: ChunkIndex | None = None,
    embedder: Any = None,
    config: Any = None,
) -> Any:
    modules = load_day23()
    retrieve_mod = modules["retrieve"]
    loaded_index = index if index is not None else load_index(strategy)
    loaded_embedder = embedder if embedder is not None else load_embedder()
    settings = config or retrieve_mod.RetrieveConfig(mode=mode, index_name=strategy)
    return retrieve_mod.Retriever(loaded_index, loaded_embedder, config=settings)
