"""Прогон вариантов на одном и том же поиске. Облако не вызывается, переформулировка выключена."""

from __future__ import annotations

import time
from typing import Any, Callable

from bridge import load_day28
from metrics import aggregate_questions, dumps, json_safe, retrieval_fingerprint
from prompts import applied_template
from settings import QUESTIONS, default_variants

_HIT_KEYS = (
    "chunk_id",
    "source",
    "title",
    "section",
    "text",
    "score",
    "vector_score",
    "lexical_score",
    "origins",
)


def make_local_agent(chat: Any, retriever: Any) -> Any:
    """Агент дня 28: полный контекст, без переформулировки и без сжатия моделью."""
    day28 = load_day28()
    settings28 = day28["settings"]
    return day28["agent"].LocalAgent(
        chat,
        retriever=retriever,
        strategy="full",
        mode=settings28.DEFAULT_MODE,
        index_name=settings28.DEFAULT_INDEX,
        rewrite=False,
        compress_model=False,
        max_attempts=settings28.MAX_ATTEMPTS,
        threshold=settings28.WEAK_CONTEXT_THRESHOLD,
        expect_backend="ollama",
    )


def slim_hit(hit: Any) -> dict[str, Any]:
    day28 = load_day28()
    data = day28["context"].hit_dict(hit)
    safe = json_safe(data)
    if not isinstance(safe, dict):
        return {}
    slim = {key: safe.get(key) for key in _HIT_KEYS if key in safe}
    if "text" not in slim:
        slim["text"] = str(safe.get("text") or safe.get("preview") or "")
    return slim


def collect_retrieval(agent: Any, specs: list[dict[str, Any]]) -> dict[str, Any]:
    """Один проход поиска дня 28. Дальше варианты получают эти же хиты."""
    found: dict[str, Any] = {}
    for spec in specs:
        hits, meta = agent.retrieve(spec["question"])
        found[spec["id"]] = {
            "question": spec["question"],
            "hits": [slim_hit(hit) for hit in hits],
            "meta": json_safe(meta),
        }
    return found


def retrieval_block(questions: dict[str, Any], *, index_name: str, mode: str) -> dict[str, Any]:
    return {
        "fingerprint": retrieval_fingerprint(questions),
        "index": index_name,
        "mode": mode,
        "rewrite": False,
        "cloud": False,
        "questions": questions,
    }


def stored_retrieval(payload: dict[str, Any], specs: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Готовый поиск из runs.json, если вопросы и тексты на месте."""
    block = payload.get("retrieval") if isinstance(payload, dict) else None
    if not isinstance(block, dict) or block.get("rewrite") or block.get("cloud"):
        return None
    questions = block.get("questions")
    if not isinstance(questions, dict):
        return None
    for spec in specs:
        row = questions.get(spec["id"])
        if not isinstance(row, dict):
            return None
        if row.get("question") != spec["question"]:
            return None
        hits = row.get("hits")
        if not isinstance(hits, list) or not hits:
            return None
        if not any(isinstance(hit, dict) and hit.get("text") for hit in hits):
            return None
    return questions


def unload_all(transport: Any, *, pause: float = 0.3, wait_seconds: float = 30.0) -> str:
    """keep_alive 0 каждой модели из /api/ps. Пустая строка значит, что список пуст."""
    try:
        status, body = transport.ps()
    except Exception as error:  # noqa: BLE001 - сбой выгрузки не должен ронять весь прогон молча
        return str(error)
    if status != 200 or not isinstance(body, dict):
        return f"HTTP {status}"
    names = []
    for item in body.get("models") or []:
        if isinstance(item, dict) and item.get("name"):
            names.append(str(item["name"]))
    for name in names:
        try:
            transport.unload(name)
        except Exception as error:  # noqa: BLE001
            return str(error)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            status, body = transport.ps()
        except Exception as error:  # noqa: BLE001
            return str(error)
        if status != 200 or not isinstance(body, dict):
            return f"HTTP {status}"
        loaded = []
        for item in body.get("models") or []:
            if isinstance(item, dict) and item.get("name"):
                loaded.append(str(item["name"]))
        if not loaded:
            return ""
        if time.monotonic() > deadline:
            return "модель осталась в /api/ps: " + ", ".join(loaded)
        time.sleep(pause)


def run_matrix(
    variants: list[dict[str, Any]],
    specs: list[dict[str, Any]],
    retrieval: dict[str, Any],
    *,
    make_chat: Callable[[dict[str, Any]], Any],
    unload: Callable[[], str],
    log: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Каждый вариант на тех же хитах. Перед вариантом вызывается unload."""
    day28 = load_day28()
    agent_module = day28["agent"]
    score = day28["score"]
    fingerprint = retrieval_fingerprint(retrieval)
    rows: list[dict[str, Any]] = []
    for variant in variants:
        note = unload() or ""
        if log:
            log(
                f"{variant['id']}: {variant['model']}, окно {variant['num_ctx']}, шаблон {variant['template']}"
            )
        if variant.get("skip"):
            rows.append(_skipped(variant, fingerprint, note, str(variant.get("skip_reason") or "")))
            continue
        try:
            chat = make_chat(variant)
            agent = make_local_agent(chat, None)
            questions: list[dict[str, Any]] = []
            with applied_template(agent_module, variant["template"]):
                for spec in specs:
                    before = len(getattr(chat, "traces", []) or [])
                    try:
                        packed = retrieval[spec["id"]]
                        result = agent.answer_from_hits(
                            spec["question"],
                            packed["hits"],
                            search_meta=packed.get("meta") or {},
                        )
                        scored = score.evaluate_control(result, spec)
                        traces = list(getattr(chat, "traces", []) or [])[before:]
                        row = _question_row(spec, result, scored, traces)
                    except Exception as error:  # noqa: BLE001
                        traces = list(getattr(chat, "traces", []) or [])[before:]
                        row = _failed_question(spec, error, traces)
                    questions.append(row)
                    if log:
                        if row.get("error"):
                            log(f"  {spec['id']}: ошибка")
                        else:
                            mark = "верно" if row.get("correct") else "неверно"
                            log(f"  {spec['id']}: {mark}")
            rows.append(_finish(variant, questions, fingerprint, note))
        except Exception as error:  # noqa: BLE001
            if log:
                log(f"  {variant['id']}: {error}")
            rows.append(_skipped(variant, fingerprint, note, str(error)))
            rows[-1]["status"] = "error"
    tail = unload() or ""
    if rows and tail and not rows[-1].get("unload_error"):
        rows[-1]["unload_after_error"] = tail
    return rows


def _question_row(spec: dict[str, Any], result: dict[str, Any], scored: dict[str, Any], traces: list[dict[str, Any]]) -> dict[str, Any]:
    first = traces[0] if traces else {}
    prompt_count = result.get("prompt_eval_count")
    if not isinstance(prompt_count, int):
        prompt_count = first.get("prompt_eval_count")
    ttft = first.get("ttft_sec") if isinstance(first, dict) else None
    return {
        "id": spec["id"],
        "correct": bool(scored.get("correct")),
        "refused": bool(scored.get("refused")),
        "format_ok": bool(result.get("format_ok")),
        "format_attempts": int(result.get("format_attempts") or 0),
        "fits_context": result.get("fits_context"),
        "prompt_eval_count": prompt_count if isinstance(prompt_count, int) else None,
        "ttft_sec": ttft if isinstance(ttft, (int, float)) and not isinstance(ttft, bool) else None,
        "attempts_metrics": [_attempt(trace) for trace in traces if isinstance(trace, dict)],
        "answer": str(result.get("answer") or "")[:2000],
        "error": "",
        "model_called": bool(result.get("model_called")),
    }


def _attempt(trace: dict[str, Any]) -> dict[str, Any]:
    return {
        "eval_count": trace.get("eval_count"),
        "eval_duration_ns": trace.get("eval_duration_ns"),
        "tokens_per_second": trace.get("tokens_per_second"),
        "ttft_sec": trace.get("ttft_sec"),
        "prompt_eval_count": trace.get("prompt_eval_count"),
        "load_seconds": trace.get("load_seconds"),
        "peak_rss_bytes": trace.get("peak_rss_bytes"),
        "ps_size_bytes": trace.get("ps_size_bytes"),
        "realized_num_ctx": trace.get("realized_num_ctx"),
    }


def _failed_question(spec: dict[str, Any], error: Exception, traces: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": spec["id"],
        "correct": False,
        "refused": False,
        "format_ok": False,
        "format_attempts": 0,
        "fits_context": None,
        "prompt_eval_count": None,
        "ttft_sec": None,
        "attempts_metrics": [_attempt(trace) for trace in traces if isinstance(trace, dict)],
        "answer": "",
        "error": str(error),
        "model_called": False,
    }


def _max_int(current: int | None, value: Any) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        return current
    if current is None or value > current:
        return value
    return current


def _min_int(current: int | None, value: Any) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        return current
    if current is None or value < current:
        return value
    return current


def _finish(variant: dict[str, Any], questions: list[dict[str, Any]], fingerprint: str, unload_error: str) -> dict[str, Any]:
    errors = [row for row in questions if row.get("error")]
    if errors:
        status = "error"
    elif len(questions) != QUESTIONS:
        status = "incomplete"
    else:
        status = "ok"
    peak = None
    ps_size = None
    realized_min = None
    realized_max = None
    cold_load = None
    for question in questions:
        for attempt in question.get("attempts_metrics") or []:
            peak = _max_int(peak, attempt.get("peak_rss_bytes"))
            ps_size = _max_int(ps_size, attempt.get("ps_size_bytes"))
            realized_min = _min_int(realized_min, attempt.get("realized_num_ctx"))
            realized_max = _max_int(realized_max, attempt.get("realized_num_ctx"))
        if cold_load is None:
            metrics = question.get("attempts_metrics") or []
            if metrics and isinstance(metrics[0].get("load_seconds"), (int, float)):
                cold_load = metrics[0]["load_seconds"]
    record = _identity(variant)
    record.update(
        {
            "status": status,
            "error": errors[0]["error"] if errors else "",
            "retrieval_fingerprint": fingerprint,
            "unload_error": unload_error,
            "peak_rss_bytes": peak,
            "ps_size_bytes": ps_size,
            "realized_num_ctx_min": realized_min,
            "realized_num_ctx_max": realized_max,
            "cold_load_seconds": cold_load,
            "questions": questions,
            "summary": aggregate_questions(questions),
        }
    )
    return record


def _skipped(variant: dict[str, Any], fingerprint: str, unload_error: str, reason: str) -> dict[str, Any]:
    record = _identity(variant)
    record.update(
        {
            "status": "missing_model",
            "error": reason,
            "retrieval_fingerprint": fingerprint,
            "unload_error": unload_error,
            "peak_rss_bytes": None,
            "ps_size_bytes": None,
            "questions": [],
        }
    )
    return record


def _identity(variant: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": variant["id"],
        "title": variant.get("title") or variant["id"],
        "model": variant.get("model"),
        "quant": variant.get("quant"),
        "num_ctx": variant.get("num_ctx"),
        "template": variant.get("template"),
        "group": variant.get("group"),
    }


def merge_payload(
    previous: dict[str, Any] | None,
    records: list[dict[str, Any]],
    retrieval: dict[str, Any] | None,
    meta: dict[str, Any],
) -> dict[str, Any]:
    """Подмешивает варианты в прошлый runs.json. Чужие успешные варианты не стирает."""
    payload = dict(previous or {})
    if not payload.get("live_run"):
        payload = {"day": 29, "variants": {}}
    payload["day"] = 29
    payload["live_run"] = True
    payload.pop("note", None)
    variants = dict(payload.get("variants") or {})
    for record in records:
        variants[str(record["id"])] = record
    payload["variants"] = variants
    if retrieval is not None:
        payload["retrieval"] = retrieval
    for key, value in meta.items():
        payload[key] = value
    if not payload.get("started_at"):
        payload["started_at"] = meta.get("finished_at")
    wanted = [item["id"] for item in default_variants()]
    payload["complete"] = all((variants.get(vid) or {}).get("status") == "ok" for vid in wanted)
    return payload


def write_json(path: Any, payload: dict[str, Any]) -> None:
    path.write_text(dumps(payload), encoding="utf-8")
