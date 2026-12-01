"""Живой прогон индексации: две нарезки, сравнение, поиск, runs.json.

python check_index.py
Первый запуск скачивает ONNX-модель FastEmbed в .cache/fastembed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from chunking import (
    CODE_MAX,
    FIXED_OVERLAP,
    FIXED_SIZE,
    SNAP_WINDOW,
    STRATEGY_FIXED,
    STRATEGY_STRUCTURAL,
    STRUCTURAL_MAX,
    chunk_documents,
)
from documents import CORPUS_DIR, PAGE_CHARS, ROOT, corpus_stats, load_corpus
from embeddings import DEFAULT_MODEL, FastEmbedEmbedder
from quality import compare_strategies
from store import ChunkIndex, INDEX_DIR, build_index, index_path, now_moscow

RUNS_PATH = ROOT / "runs.json"
QUERIES = (
    "Как агент дня 20 разруливает одинаковые имена инструментов MCP?",
    "Что делает планировщик scheduler и как он вызывает collect_metrics?",
)


def slim_flags(rows: list[dict], limit: int = 12) -> list[dict]:
    flagged = [
        row
        for row in rows
        if row.get("breaks_sentence")
        or row.get("breaks_function")
        or row.get("breaks_table")
        or row.get("breaks_list")
        or row.get("orphan_heading")
        or row.get("missing_heading")
        or row.get("code_without_signature")
    ]
    return flagged[:limit]


def search_payload(index: ChunkIndex, embedder: FastEmbedEmbedder, query: str, k: int = 3) -> dict:
    hits = index.search_text(query, embedder, k=k)
    return {"query": query, "strategy": index.meta.get("strategy"), "hits": [hit.as_dict() for hit in hits]}


def main() -> int:
    print("Загружаю корпус...", flush=True)
    documents = load_corpus(CORPUS_DIR)
    stats = corpus_stats(documents)
    print(
        f"Корпус: {stats['file_count']} файлов, {stats['characters']} знаков, "
        f"≈{stats['pages_approx']} стр. (по {PAGE_CHARS} знаков), типы {stats['types']}",
        flush=True,
    )

    fixed_chunks = chunk_documents(documents, STRATEGY_FIXED, size=FIXED_SIZE, overlap=FIXED_OVERLAP)
    structural_chunks = chunk_documents(documents, STRATEGY_STRUCTURAL, max_section=STRUCTURAL_MAX)
    print(f"Нарезка fixed: {len(fixed_chunks)} чанков; structural: {len(structural_chunks)}", flush=True)

    comparison = compare_strategies(
        documents,
        {STRATEGY_FIXED: fixed_chunks, STRATEGY_STRUCTURAL: structural_chunks},
    )
    for name, summary in comparison["strategies"].items():
        sizes = summary["sizes"]
        breaks = summary["breaks"]
        lost = summary["lost_context"]
        print(
            f"{name}: чанков {sizes['count']}, размер {sizes['min']}–{sizes['max']} "
            f"(среднее {sizes['mean']}, медиана {sizes['median']}), "
            f"разрывы {breaks['any']} (предл. {breaks['sentence']}, функ. {breaks['function']}, "
            f"табл. {breaks['table']}, списки {breaks['list']}), "
            f"без контекста {lost['any']} (оторванный заголовок {lost['orphan_heading']}, "
            f"без заголовка {lost['missing_heading']}, код без сигнатуры {lost['code_without_signature']})",
            flush=True,
        )

    print(f"Генерирую эмбеддинги моделью {DEFAULT_MODEL}...", flush=True)
    embedder = FastEmbedEmbedder(model_name=DEFAULT_MODEL)
    extra = {
        "corpus_files": stats["file_count"],
        "corpus_characters": stats["characters"],
        "chunking": {
            "fixed_size": FIXED_SIZE,
            "fixed_overlap": FIXED_OVERLAP,
            "snap_window": SNAP_WINDOW,
            "structural_max": STRUCTURAL_MAX,
            "code_max": CODE_MAX,
        },
    }
    fixed_index = build_index(
        fixed_chunks,
        embedder,
        index_path(STRATEGY_FIXED, INDEX_DIR),
        extra_meta=extra,
    )
    structural_index = build_index(
        structural_chunks,
        embedder,
        index_path(STRATEGY_STRUCTURAL, INDEX_DIR),
        extra_meta=extra,
    )
    # Проверяем, что индекс открывается без повторной генерации.
    reloaded = ChunkIndex.load(fixed_index.path)
    if reloaded.size != fixed_index.size:
        raise RuntimeError("Перезагрузка индекса изменила число чанков")

    searches = []
    for query in QUERIES:
        for index in (fixed_index, structural_index):
            payload = search_payload(index, embedder, query, k=3)
            searches.append(payload)
            top = payload["hits"][0] if payload["hits"] else {}
            print(
                f"Поиск [{index.meta.get('strategy')}] {query!r} → "
                f"{top.get('source')} / {top.get('section')} ({top.get('score')})",
                flush=True,
            )

    runs = {
        "built_at": now_moscow(),
        "timezone": "Europe/Moscow",
        "model": embedder.model_name,
        "embedding_dim": embedder.dim,
        "chunking": extra["chunking"],
        "corpus": stats,
        "strategies": comparison["strategies"],
        "indexes": {
            STRATEGY_FIXED: {
                "path": fixed_index.path.relative_to(ROOT).as_posix(),
                "bytes": fixed_index.path.stat().st_size,
                "chunks": fixed_index.size,
                "saved_at": fixed_index.meta.get("saved_at") or fixed_index.meta.get("built_at"),
            },
            STRATEGY_STRUCTURAL: {
                "path": structural_index.path.relative_to(ROOT).as_posix(),
                "bytes": structural_index.path.stat().st_size,
                "chunks": structural_index.size,
                "saved_at": structural_index.meta.get("saved_at") or structural_index.meta.get("built_at"),
            },
        },
        "search": searches,
        "flag_examples": {
            STRATEGY_FIXED: slim_flags(comparison["flags"][STRATEGY_FIXED]),
            STRATEGY_STRUCTURAL: slim_flags(comparison["flags"][STRATEGY_STRUCTURAL]),
        },
    }
    RUNS_PATH.write_text(json.dumps(runs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Записано {RUNS_PATH.name}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
