"""Оценка поиска и ответов: нужный чанк, мусор в контексте, верность ответа.

Правила must/any_of/words и «нужный чанк в выдаче» совпадают с днём 22.
Мусор — чанк контекста не из source_doc или без подстрок evidence.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from hits import hit_field

ROOT = Path(__file__).resolve().parent
DAY22_EVAL = ROOT.parent / "day22" / "eval.py"


def _load_day22_eval():
    name = "day22_eval"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, DAY22_EVAL)
    if spec is None or spec.loader is None:
        raise ImportError(f"Не удалось загрузить {DAY22_EVAL}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_DAY22 = _load_day22_eval()

ERROR_RETRIEVAL = _DAY22.ERROR_RETRIEVAL
ERROR_GENERATION = _DAY22.ERROR_GENERATION
normalize_path = _DAY22.normalize_path
source_matches = _DAY22.source_matches
hit_text = _DAY22.hit_text
prepare = _DAY22.prepare
contains = _DAY22.contains
has_word = _DAY22.has_word
answer_is_correct = _DAY22.answer_is_correct
needed_chunk_found = _DAY22.needed_chunk_found
classify_error = _DAY22.classify_error
error_label = _DAY22.error_label


def chunk_is_useful(hit: Any, spec: dict[str, Any]) -> bool:
    expected = spec.get("source_doc") or ""
    if not source_matches(str(hit_field(hit, "source") or hit_field(hit, "file") or ""), expected):
        return False
    evidence = list(spec.get("evidence") or [])
    if not evidence:
        return True
    text = hit_text(hit)
    return any(contains(text, item) for item in evidence)


def is_junk_chunk(hit: Any, spec: dict[str, Any]) -> bool:
    return not chunk_is_useful(hit, spec)


def count_junk(hits: list[Any], spec: dict[str, Any]) -> int:
    return sum(1 for hit in hits or [] if is_junk_chunk(hit, spec))


def evaluate_retrieval(hits: list[Any], spec: dict[str, Any]) -> dict[str, Any]:
    found = needed_chunk_found(hits, spec)
    junk = count_junk(hits, spec)
    return {
        "chunk_found": found,
        "junk": junk,
        "context_size": len(hits or []),
        "useful": len(hits or []) - junk,
    }


def evaluate_answer(answer: str, hits: list[Any], spec: dict[str, Any]) -> dict[str, Any]:
    correct = answer_is_correct(answer, spec)
    retrieval = evaluate_retrieval(hits, spec)
    error = classify_error(rag_correct=correct, chunk_found=retrieval["chunk_found"])
    return {
        **retrieval,
        "correct": correct,
        "error": error,
        "error_label": error_label(error),
    }
