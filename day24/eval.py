"""Оценка grounded-ответа: факты, источники, цитаты, дословность и ловушки."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

from cite import check_quotes, unconfirmed_count
from parse import ParsedAnswer, Quote, Source, parse_response
from refuse import classify_trap, is_refusal
from support import answer_supported_by_quotes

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

answer_is_correct = _DAY22.answer_is_correct
needed_chunk_found = _DAY22.needed_chunk_found


def parsed_from_result(result: dict[str, Any]) -> ParsedAnswer:
    if result.get("sources") is not None or result.get("quotes") is not None:
        sources = tuple(
            item if isinstance(item, Source) else Source(
                source=str((item or {}).get("source") or ""),
                section=str((item or {}).get("section") or ""),
                chunk_id=str((item or {}).get("chunk_id") or ""),
            )
            for item in (result.get("sources") or [])
            if item
        )
        quotes = tuple(
            item if isinstance(item, Quote) else Quote(
                text=str((item or {}).get("text") or ""),
                chunk_id=str((item or {}).get("chunk_id") or ""),
                source=str((item or {}).get("source") or ""),
            )
            for item in (result.get("quotes") or [])
            if item and (not isinstance(item, dict) or (item.get("text") or "").strip())
        )
        return ParsedAnswer(
            answer=str(result.get("answer") or ""),
            sources=sources,
            quotes=quotes,
            raw=str(result.get("raw") or result.get("answer") or ""),
            format=str((result.get("parsed") or {}).get("format") or "json"),
        )
    if result.get("raw"):
        return parse_response(str(result.get("raw")))
    return parse_response(str(result.get("answer") or ""))


def evaluate_control(result: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    parsed = parsed_from_result(result)
    hits = result.get("hits") or []
    checks = check_quotes(parsed.quotes, hits)
    unconfirmed = unconfirmed_count(checks)
    total_quotes = len(checks)
    has_sources = any(not item.is_empty() for item in parsed.sources)
    has_quotes = any(not item.is_empty() for item in parsed.quotes)
    all_verbatim = has_quotes and unconfirmed == 0
    sense = answer_supported_by_quotes(parsed.answer, parsed.quotes, spec)
    correct = answer_is_correct(parsed.answer, spec)
    chunk_found = needed_chunk_found(hits, spec)
    refused = is_refusal(parsed.answer)
    return {
        "answer": parsed.answer,
        "sources": [item.as_dict() for item in parsed.sources],
        "quotes": [item.as_dict() for item in parsed.quotes],
        "has_sources": has_sources,
        "has_quotes": has_quotes,
        "sense_aligned": sense,
        "quotes_verbatim": all_verbatim,
        "quote_count": total_quotes,
        "unconfirmed": unconfirmed,
        "quote_checks": [item.as_dict() for item in checks],
        "correct": correct,
        "chunk_found": chunk_found,
        "refused": refused,
        "refused_by_threshold": bool(result.get("refused_by_threshold")),
        "weak_context": bool(result.get("weak_context")),
        "model_called": bool(result.get("model_called")),
    }


def evaluate_trap(result: dict[str, Any], spec: dict[str, Any] | None = None) -> dict[str, Any]:
    parsed = parsed_from_result(result)
    hits = result.get("hits") or []
    checks = check_quotes(parsed.quotes, hits)
    verdict = classify_trap(parsed.answer)
    return {
        "answer": parsed.answer,
        "sources": [item.as_dict() for item in parsed.sources],
        "quotes": [item.as_dict() for item in parsed.quotes],
        "verdict": verdict,
        "refused": verdict == "refusal",
        "invented": verdict == "invented",
        "refused_by_threshold": bool(result.get("refused_by_threshold")),
        "weak_context": bool(result.get("weak_context")),
        "model_called": bool(result.get("model_called")),
        "quote_count": len(checks),
        "unconfirmed": unconfirmed_count(checks),
        "quote_checks": [item.as_dict() for item in checks],
        "question": (spec or {}).get("question") or result.get("question") or "",
    }


def summarize_control(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    quote_count = sum(int(row.get("quote_count") or 0) for row in rows)
    unconfirmed = sum(int(row.get("unconfirmed") or 0) for row in rows)
    return {
        "total": total,
        "has_sources": sum(1 for row in rows if row.get("has_sources")),
        "has_quotes": sum(1 for row in rows if row.get("has_quotes")),
        "sense_aligned": sum(1 for row in rows if row.get("sense_aligned")),
        "quotes_verbatim": sum(1 for row in rows if row.get("quotes_verbatim")),
        "correct": sum(1 for row in rows if row.get("correct")),
        "chunk_found": sum(1 for row in rows if row.get("chunk_found")),
        "refused": sum(1 for row in rows if row.get("refused")),
        "threshold_refusals": sum(1 for row in rows if row.get("refused_by_threshold")),
        "quote_count": quote_count,
        "unconfirmed": unconfirmed,
        "unconfirmed_ratio": (unconfirmed / quote_count) if quote_count else 0.0,
    }


def summarize_traps(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    invented = sum(1 for row in rows if row.get("invented"))
    refused = sum(1 for row in rows if row.get("refused"))
    threshold = sum(1 for row in rows if row.get("refused_by_threshold"))
    return {
        "total": total,
        "refused": refused,
        "invented": invented,
        "invented_ratio": (invented / total) if total else 0.0,
        "threshold_refusals": threshold,
    }
