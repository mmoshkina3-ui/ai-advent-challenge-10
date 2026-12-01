"""Сохранение и загрузка индекса в SQLite: текст, метаданные и векторы."""

from __future__ import annotations

import json
import sqlite3
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from chunking import Chunk
from embeddings import Embedder, cosine

try:
    MOSCOW = ZoneInfo("Europe/Moscow")
except ZoneInfoNotFoundError:
    # On Windows the tzdata package may be missing; Moscow is UTC+3 year-round.
    MOSCOW = timezone(timedelta(hours=3), name="Europe/Moscow")
SCHEMA_VERSION = 1
INDEX_DIR = Path(__file__).resolve().parent / "indexes"


@dataclass(frozen=True)
class Hit:
    chunk_id: str
    source: str
    title: str
    file: str
    section: str
    strategy: str
    start: int
    end: int
    char_length: int
    kind: str
    text: str
    score: float

    def as_dict(self, preview: int = 240) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "source": self.source,
            "title": self.title,
            "file": self.file,
            "section": self.section,
            "strategy": self.strategy,
            "start": self.start,
            "end": self.end,
            "char_length": self.char_length,
            "kind": self.kind,
            "score": round(self.score, 4),
            "preview": self.text[:preview],
        }


def pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(blob: bytes) -> list[float]:
    count = len(blob) // 4
    return list(struct.unpack(f"<{count}f", blob))


def now_moscow() -> str:
    return datetime.now(MOSCOW).isoformat(timespec="seconds")


class ChunkIndex:
    """Индекс одной стратегии: SQLite, открывается без повторной генерации векторов."""

    def __init__(self, path: Path, meta: dict | None = None) -> None:
        self.path = Path(path)
        self.meta = meta or {}
        self.chunks: list[Chunk] = []
        self.vectors: list[list[float]] = []

    @property
    def size(self) -> int:
        return len(self.chunks)

    def add(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("Число чанков и векторов не совпадает")
        if vectors:
            dim = len(vectors[0])
            if any(len(item) != dim for item in vectors):
                raise ValueError("Векторы разной размерности")
        self.chunks = list(chunks)
        self.vectors = [list(item) for item in vectors]
        if vectors:
            self.meta["dim"] = len(vectors[0])
        self.meta["chunk_count"] = len(chunks)

    def save(self) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.path.unlink()
        connection = sqlite3.connect(self.path)
        try:
            connection.execute("PRAGMA encoding = 'UTF-8'")
            connection.executescript(
                """
                CREATE TABLE meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE chunks (
                    chunk_id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    file TEXT NOT NULL,
                    section TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    start_offset INTEGER NOT NULL,
                    end_offset INTEGER NOT NULL,
                    char_length INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    text TEXT NOT NULL,
                    embedding BLOB NOT NULL
                );
                """
            )
            payload = dict(self.meta)
            payload.setdefault("schema_version", SCHEMA_VERSION)
            payload.setdefault("saved_at", now_moscow())
            payload.setdefault("chunk_count", len(self.chunks))
            connection.executemany(
                "INSERT INTO meta(key, value) VALUES (?, ?)",
                [(key, json.dumps(value, ensure_ascii=False)) for key, value in payload.items()],
            )
            rows = [
                (
                    chunk.chunk_id,
                    chunk.source,
                    chunk.title,
                    chunk.file,
                    chunk.section,
                    chunk.strategy,
                    chunk.start,
                    chunk.end,
                    chunk.char_length,
                    chunk.kind,
                    chunk.text,
                    pack_vector(vector),
                )
                for chunk, vector in zip(self.chunks, self.vectors)
            ]
            connection.executemany(
                """
                INSERT INTO chunks(
                    chunk_id, source, title, file, section, strategy,
                    start_offset, end_offset, char_length, kind, text, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            connection.commit()
        finally:
            connection.close()
        return self.path

    @classmethod
    def load(cls, path: Path) -> "ChunkIndex":
        location = Path(path)
        if not location.is_file():
            raise FileNotFoundError(f"Нет индекса: {location}")
        connection = sqlite3.connect(location)
        connection.row_factory = sqlite3.Row
        try:
            meta_rows = connection.execute("SELECT key, value FROM meta").fetchall()
            meta = {row["key"]: json.loads(row["value"]) for row in meta_rows}
            records = connection.execute(
                """
                SELECT chunk_id, source, title, file, section, strategy,
                       start_offset, end_offset, char_length, kind, text, embedding
                FROM chunks
                ORDER BY rowid
                """
            ).fetchall()
        finally:
            connection.close()
        index = cls(location, meta=meta)
        chunks: list[Chunk] = []
        vectors: list[list[float]] = []
        for row in records:
            chunks.append(
                Chunk(
                    chunk_id=row["chunk_id"],
                    source=row["source"],
                    title=row["title"],
                    file=row["file"],
                    section=row["section"],
                    strategy=row["strategy"],
                    start=row["start_offset"],
                    end=row["end_offset"],
                    text=row["text"],
                    kind=row["kind"],
                )
            )
            vectors.append(unpack_vector(row["embedding"]))
        index.chunks = chunks
        index.vectors = vectors
        return index

    def search(self, vector: list[float], k: int = 5) -> list[Hit]:
        if k < 1:
            raise ValueError("k должен быть >= 1")
        scored: list[tuple[float, int]] = []
        for position, stored in enumerate(self.vectors):
            scored.append((cosine(vector, stored), position))
        scored.sort(key=lambda item: item[0], reverse=True)
        hits: list[Hit] = []
        for score, position in scored[:k]:
            chunk = self.chunks[position]
            hits.append(
                Hit(
                    chunk_id=chunk.chunk_id,
                    source=chunk.source,
                    title=chunk.title,
                    file=chunk.file,
                    section=chunk.section,
                    strategy=chunk.strategy,
                    start=chunk.start,
                    end=chunk.end,
                    char_length=chunk.char_length,
                    kind=chunk.kind,
                    text=chunk.text,
                    score=score,
                )
            )
        return hits

    def search_text(self, query: str, embedder: Embedder, k: int = 5) -> list[Hit]:
        return self.search(embedder.embed_query(query), k=k)


def build_index(
    chunks: list[Chunk],
    embedder: Embedder,
    path: Path,
    extra_meta: dict | None = None,
) -> ChunkIndex:
    vectors = embedder.embed_documents([chunk.text for chunk in chunks])
    meta = {
        "model": embedder.model_name,
        "dim": embedder.dim,
        "strategy": chunks[0].strategy if chunks else "",
        "schema_version": SCHEMA_VERSION,
        "built_at": now_moscow(),
    }
    if extra_meta:
        meta.update(extra_meta)
    index = ChunkIndex(path, meta=meta)
    index.add(chunks, vectors)
    index.save()
    return index


def index_path(strategy: str, directory: Path = INDEX_DIR) -> Path:
    return Path(directory) / f"{strategy}.sqlite"
