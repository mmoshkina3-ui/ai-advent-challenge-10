"""Эмбеддинги для индекса: FastEmbed и детерминированная заглушка для тестов."""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
from typing import Protocol

ROOT = Path(__file__).resolve().parent
DEFAULT_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_DIM = 384
DEFAULT_CACHE = ROOT / ".cache" / "fastembed"
# E5-модели ожидают префиксы passage/query, иначе качество поиска падает.
PASSAGE_PREFIX = "passage: "
QUERY_PREFIX = "query: "


def uses_e5_prefix(model_name: str) -> bool:
    lowered = model_name.lower()
    return "e5-" in lowered or lowered.endswith("/e5") or "/e5-" in lowered


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        ...

    def embed_query(self, text: str) -> list[float]:
        ...


def l2_normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return list(vector)
    return [value / norm for value in vector]


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("Векторы разной длины")
    return sum(a * b for a, b in zip(left, right))


class HashEmbedder:
    """Плотный детерминированный вектор без модели. Только для unittest."""

    def __init__(self, dim: int = 32, model_name: str = "hash-stub") -> None:
        if dim < 8:
            raise ValueError("dim должен быть >= 8")
        self.dim = dim
        self.model_name = model_name

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        tokens = text.split() or [text]
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            for index in range(self.dim):
                # Two bytes per dimension, signed.
                raw = int.from_bytes(digest[index % 16: index % 16 + 2], "little", signed=False)
                vector[index] += (raw % 2000) / 1000.0 - 1.0
        return l2_normalize(vector)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed_one(text)


class FastEmbedEmbedder:
    """Локальные ONNX-эмбеддинги через fastembed, без PyTorch."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        cache_dir: Path | None = None,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = Path(cache_dir or os.environ.get("FASTEMBED_CACHE_PATH") or DEFAULT_CACHE)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._model = None
        self.uses_prefix = uses_e5_prefix(model_name)
        self.dim = DEFAULT_DIM

    def _load(self):
        if self._model is not None:
            return self._model
        from fastembed import TextEmbedding

        self._model = TextEmbedding(model_name=self.model_name, cache_dir=str(self.cache_dir))
        # Узнать размерность по одному короткому вектору.
        probe = list(self._model.embed(["probe"]))[0]
        self.dim = int(len(probe))
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        prepared = [PASSAGE_PREFIX + text if self.uses_prefix else text for text in texts]
        return [l2_normalize([float(value) for value in vector]) for vector in model.embed(prepared)]

    def embed_query(self, text: str) -> list[float]:
        model = self._load()
        prepared = QUERY_PREFIX + text if self.uses_prefix else text
        vector = list(model.embed([prepared]))[0]
        return l2_normalize([float(value) for value in vector])


def open_embedder(kind: str = "fastembed", **kwargs) -> Embedder:
    if kind in {"hash", "stub"}:
        return HashEmbedder(**kwargs)
    if kind in {"fastembed", "real"}:
        return FastEmbedEmbedder(**kwargs)
    raise ValueError(f"Неизвестный embedder: {kind}")
