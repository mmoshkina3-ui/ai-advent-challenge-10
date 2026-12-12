"""Прогон способов на одном поиске. Облако не вызывается, переформулировка выключена.

Оценка - evaluate_control и evaluate_trap дня 28, без своей шкалы.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable

from approaches import run_question
from bridge import core, load_day29
from settings import DEFAULT_MODEL, NUM_CTX, default_approach_ids


def dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def stored_questions(questions: Any, specs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Те же правила, что у дня 29: вопрос совпал и в хитах есть текст."""
    if not isinstance(questions, dict):
        return None
    payload = {"retrieval": {"questions": questions, "rewrite": False, "cloud": False}}
    return load_day29()["runner"].stored_retrieval(payload, specs)


def _fingerprint(questions: dict[str, Any]) -> str:
    return load_day29()["metrics"].retrieval_fingerprint(questions)


def _day29_fingerprint(payload: dict[str, Any] | None) -> str | None:
    if not isinstance(payload, dict):
        return None
    block = payload.get("retrieval")
    if not isinstance(block, dict) or block.get("rewrite") or block.get("cloud"):
        return None
    if isinstance(block.get("fingerprint"), str) and block.get("fingerprint"):
        return str(block["fingerprint"])
    questions = block.get("questions")
    if isinstance(questions, dict) and questions:
        return _fingerprint(questions)
    return None


def resolve_retrieval(
    improve_payload: dict[str, Any] | None,
    day29_payload: dict[str, Any] | None,
    control_specs: list[dict[str, Any]],
    trap_specs: list[dict[str, Any]],
    *,
    refresh: bool,
    search: Callable[[list[dict[str, Any]]], dict[str, Any]],
    index_name: str,
    mode: str,
) -> dict[str, Any]:
    """Контрольные чанки дня 29, если они уже записаны. Ловушки ищутся так же, отдельным блоком."""
    control_q = None
    trap_q = None
    controls_source = ""
    traps_source = ""
    improve_block = {}
    if isinstance(improve_payload, dict) and isinstance(improve_payload.get("retrieval"), dict):
        improve_block = improve_payload["retrieval"]
    if not refresh:
        control_q = stored_questions(improve_block.get("questions"), control_specs)
        trap_q = stored_questions(improve_block.get("traps"), trap_specs)
        if control_q is not None:
            controls_source = "runs.json"
        if trap_q is not None:
            traps_source = "runs.json"
        if control_q is None and isinstance(day29_payload, dict):
            found = load_day29()["runner"].stored_retrieval(day29_payload, control_specs)
            if found is not None:
                control_q = found
                controls_source = "day29/runs.json"
    if control_q is None:
        control_q = search(control_specs)
        controls_source = "search"
    if trap_q is None:
        trap_q = search(trap_specs)
        traps_source = "search"
    own = _fingerprint(control_q)
    day29_fp = _day29_fingerprint(day29_payload)
    same: bool | None
    if day29_fp:
        same = day29_fp == own
    else:
        same = None
    return {
        "fingerprint": own,
        "day29_fingerprint": day29_fp,
        "same_as_day29": same,
        "controls_source": controls_source,
        "traps_source": traps_source,
        "index": index_name,
        "mode": mode,
        "rewrite": False,
        "cloud": False,
        "questions": control_q,
        "traps": trap_q,
    }


def _retrieved(hits: list[Any]) -> list[dict[str, Any]]:
    rows = []
    for rank, hit in enumerate(hits or [], start=1):
        if not isinstance(hit, dict):
            continue
        rows.append(
            {
                "rank": rank,
                "chunk_id": str(hit.get("chunk_id") or ""),
                "source": str(hit.get("source") or ""),
                "section": str(hit.get("section") or ""),
            }
        )
    return rows


def _latency(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _question_row(
    spec: dict[str, Any],
    scored: dict[str, Any],
    outcome: dict[str, Any],
    hits: list[Any],
    kind: str,
    error: str,
) -> dict[str, Any]:
    extra = outcome.get("extra") or {}
    evidence = None
    if kind == "control" and not error:
        evidence = bool(core()["eval"].needed_chunk_found(hits, spec))
    return {
        "id": spec["id"],
        "kind": kind,
        "correct": bool(scored.get("correct")) if kind == "control" and not error else False if kind == "control" else None,
        "refused": bool(scored.get("refused")) if not error else False,
        "invented": bool(scored.get("invented")) if kind == "trap" and not error else False,
        "verdict": "" if error else str(scored.get("verdict") or ""),
        "chunk_found": None if error or kind != "control" else scored.get("chunk_found"),
        "evidence_in_retrieval": evidence,
        "answer": "" if error else str(scored.get("answer") or "")[:2000],
        "retrieved": _retrieved(hits),
        "prompt_chunk_ids": [] if error else list(outcome.get("prompt_chunk_ids") or []),
        "latency_sec": None if error else _latency((outcome.get("result") or {}).get("latency_sec")),
        "model_calls": 0 if error else int(extra.get("calls") or 0),
        "refusal_retry": False if error else bool(extra.get("refusal_retry")),
        "quote_found": None if error else extra.get("quote_found"),
        "quote_chunk_id": "" if error else str(extra.get("quote_chunk_id") or ""),
        "schema_used": None if error else bool(extra.get("schema_used")),
        "error": error,
    }


def _one(
    approach_id: str,
    spec: dict[str, Any],
    questions: dict[str, Any],
    chat: Any,
    kind: str,
) -> dict[str, Any]:
    packed = questions.get(spec["id"]) if isinstance(questions, dict) else None
    hits = list((packed or {}).get("hits") or []) if isinstance(packed, dict) else []
    try:
        if not hits:
            raise RuntimeError(f"Нет чанков для {spec['id']}")
        outcome = run_question(approach_id, spec["question"], hits, chat)
        if kind == "trap":
            scored = load_day29()["score"].evaluate_trap(outcome["result"], spec)
        else:
            scored = load_day29()["score"].evaluate_control(outcome["result"], spec)
        return _question_row(spec, scored, outcome, hits, kind, "")
    except Exception as error:  # noqa: BLE001 - один вопрос не роняет остальные
        return _question_row(spec, {}, {"extra": {}, "prompt_chunk_ids": [], "result": {}}, hits, kind, str(error))


def _summarize(rows: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    latencies = [float(row["latency_sec"]) for row in rows if _latency(row.get("latency_sec")) is not None]
    summary: dict[str, Any] = {
        "total": len(rows),
        "refused": sum(1 for row in rows if row.get("refused")),
        "latency_sec_sum": round(sum(latencies), 4) if latencies else None,
        "model_calls": sum(int(row.get("model_calls") or 0) for row in rows),
        "errors": sum(1 for row in rows if row.get("error")),
    }
    if kind == "control":
        summary["correct"] = sum(1 for row in rows if row.get("correct"))
        summary["evidence_in_retrieval"] = sum(1 for row in rows if row.get("evidence_in_retrieval"))
    else:
        summary["invented"] = sum(1 for row in rows if row.get("invented"))
    return summary


def run_approaches(
    approaches: list[dict[str, Any]],
    model: str,
    control_specs: list[dict[str, Any]],
    trap_specs: list[dict[str, Any]],
    retrieval: dict[str, Any],
    *,
    make_chat: Callable[[dict[str, Any], str], Any],
    unload: Callable[[], str],
    log: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Каждый способ на тех же контрольных чанках и на своих чанках ловушек."""
    records = []
    controls_q = retrieval.get("questions") or {}
    traps_q = retrieval.get("traps") or {}
    fingerprint = str(retrieval.get("fingerprint") or "")
    for approach in approaches:
        note = unload() or ""
        if log:
            log(f"{approach['id']}: {model}, окно {NUM_CTX}")
        started = time.perf_counter()
        try:
            chat = make_chat(approach, model)
            control_rows = [_one(approach["id"], spec, controls_q, chat, "control") for spec in control_specs]
            trap_rows = [_one(approach["id"], spec, traps_q, chat, "trap") for spec in trap_specs]
        except Exception as error:  # noqa: BLE001
            if log:
                log(f"  {approach['id']}: {error}")
            records.append(_shell(approach, model, fingerprint, note, "error", str(error), time.perf_counter() - started))
            continue
        wall = time.perf_counter() - started
        failed = [row for row in control_rows + trap_rows if row.get("error")]
        status = "error" if failed else "ok"
        if len(control_rows) != len(control_specs) or len(trap_rows) != len(trap_specs):
            status = "incomplete"
        record = _shell(approach, model, fingerprint, note, status, failed[0]["error"] if failed else "", wall)
        record["controls"] = {"summary": _summarize(control_rows, "control"), "questions": control_rows}
        record["traps"] = {"summary": _summarize(trap_rows, "trap"), "questions": trap_rows}
        if log:
            summary = record["controls"]["summary"]
            traps = record["traps"]["summary"]
            log(
                f"  верных {summary['correct']} из {summary['total']}, "
                f"отказы {summary['refused']}, ловушки-отказы {traps['refused']} из {traps['total']}"
            )
        records.append(record)
    tail = unload() or ""
    if records and tail and not records[-1].get("unload_error"):
        records[-1]["unload_after_error"] = tail
    return records


def _shell(
    approach: dict[str, Any],
    model: str,
    fingerprint: str,
    unload_error: str,
    status: str,
    error: str,
    wall: float,
) -> dict[str, Any]:
    return {
        "id": f"{approach['id']}|{model}",
        "approach": approach["id"],
        "title": approach.get("title") or approach["id"],
        "model": model,
        "num_ctx": NUM_CTX,
        "status": status,
        "error": error,
        "unload_error": unload_error,
        "wall_sec": round(wall, 4),
        "retrieval_fingerprint": fingerprint,
        "controls": {"summary": {"total": 0, "correct": 0, "refused": 0}, "questions": []},
        "traps": {"summary": {"total": 0, "refused": 0, "invented": 0}, "questions": []},
    }


def _complete(bucket: dict[str, Any]) -> bool:
    for aid in default_approach_ids():
        row = bucket.get(f"{aid}|{DEFAULT_MODEL}") or {}
        if row.get("status") != "ok":
            return False
    return True


def merge_payload(
    previous: dict[str, Any] | None,
    records: list[dict[str, Any]],
    retrieval: dict[str, Any] | None,
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Дописывает способы. Чужой успешный способ и day29/runs.json не трогает."""
    payload = dict(previous or {})
    if not payload.get("live_run"):
        payload = {"day": "29-improve", "approaches": {}}
    payload["day"] = "29-improve"
    payload["live_run"] = True
    payload.pop("note", None)
    bucket = dict(payload.get("approaches") or {})
    for record in records:
        bucket[str(record["id"])] = record
    payload["approaches"] = bucket
    if retrieval is not None:
        payload["retrieval"] = retrieval
    for key, value in meta.items():
        payload[key] = value
    if not payload.get("started_at"):
        payload["started_at"] = meta.get("finished_at")
    payload["complete"] = _complete(bucket)
    return payload
