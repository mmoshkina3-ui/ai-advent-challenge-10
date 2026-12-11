"""Сводка замеров и разбор потокового ответа. Сеть здесь не нужна."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def tokens_per_second(count: int | None, duration_ns: int | None) -> float | None:
    """Та же формула, что day26.measure.tokens_per_second: count / секунды."""
    if not isinstance(count, int) or not isinstance(duration_ns, int):
        return None
    if isinstance(count, bool) or isinstance(duration_ns, bool):
        return None
    if count <= 0 or duration_ns <= 0:
        return None
    return count / (duration_ns / 1_000_000_000)


def median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return (float(ordered[mid - 1]) + float(ordered[mid])) / 2


def fold_stream_objects(chunks: list[tuple[float, dict]]) -> dict[str, Any]:
    """Склеивает объекты потока Ollama.

    chunks: пары (секунды от старта запроса, JSON-объект).
    Время до первого токена - отметка первого куска с непробельным текстом.
    """
    parts: list[str] = []
    ttft: float | None = None
    final: dict[str, Any] = {}
    for stamp, obj in chunks:
        if not isinstance(obj, dict):
            continue
        message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        piece = ""
        if isinstance(message.get("content"), str):
            piece = message["content"]
        elif isinstance(obj.get("response"), str):
            piece = obj["response"]
        if piece.strip() and ttft is None:
            ttft = float(stamp)
        if piece:
            parts.append(piece)
        if obj.get("done") is True:
            final = obj
        elif "error" in obj and obj.get("done") is not False and not final:
            final = obj
    return {"content": "".join(parts), "ttft_sec": ttft, "final": final}


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value <= 0:
        return None
    return value


def aggregate_questions(questions: list[dict[str, Any]]) -> dict[str, Any]:
    """Сводка варианта из вопросов. Пустые метрики остаются пустыми, нулём не подменяются."""
    correct = 0
    refused = 0
    overflow = 0
    fit = 0
    format_ok = 0
    eval_count = 0
    eval_ns = 0
    have_speed = False
    ttfts: list[float] = []
    warm_values: list[float] = []
    cold: float | None = None
    prompt_counts: list[int] = []
    for index, question in enumerate(questions):
        if question.get("correct") is True:
            correct += 1
        if question.get("refused") is True:
            refused += 1
        if question.get("fits_context") == "overflow":
            overflow += 1
        if question.get("fits_context") == "fit":
            fit += 1
        if question.get("format_ok") is True:
            format_ok += 1
        prompt_count = question.get("prompt_eval_count")
        if isinstance(prompt_count, int) and not isinstance(prompt_count, bool) and prompt_count > 0:
            prompt_counts.append(prompt_count)
        ttft = question.get("ttft_sec")
        if isinstance(ttft, (int, float)) and not isinstance(ttft, bool) and ttft >= 0:
            value = float(ttft)
            ttfts.append(value)
            if index == 0:
                cold = value
            else:
                warm_values.append(value)
        for attempt in question.get("attempts_metrics") or []:
            if not isinstance(attempt, dict):
                continue
            count = attempt.get("eval_count")
            duration = attempt.get("eval_duration_ns")
            if _positive_int(count) is None or _positive_int(duration) is None:
                continue
            eval_count += int(count)
            eval_ns += int(duration)
            have_speed = True
    speed = tokens_per_second(eval_count, eval_ns) if have_speed else None
    warm = median(warm_values) if warm_values else None
    prompt_mean = round(sum(prompt_counts) / len(prompt_counts), 1) if prompt_counts else None
    return {
        "correct": correct,
        "total": len(questions),
        "refused": refused,
        "overflow": overflow,
        "fit": fit,
        "format_ok": format_ok,
        "tokens_per_second": None if speed is None else round(speed, 4),
        "ttft_sec": None if not ttfts else round(median(ttfts) or 0.0, 4),
        "ttft_cold_sec": None if cold is None else round(cold, 4),
        "ttft_warm_sec": None if warm is None else round(warm, 4),
        "prompt_eval_mean": prompt_mean,
        "eval_count": eval_count if have_speed else None,
        "eval_duration_ns": eval_ns if have_speed else None,
    }


def retrieval_fingerprint(questions: dict[str, Any]) -> str:
    parts: list[str] = []
    for qid in sorted(questions):
        row = questions[qid] if isinstance(questions[qid], dict) else {}
        ids = []
        for hit in row.get("hits") or []:
            if isinstance(hit, dict):
                ids.append(str(hit.get("chunk_id") or ""))
        parts.append(qid + "=" + ",".join(ids))
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return digest[:16]


def json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return None
        return value
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return json_safe(item())
        except Exception:
            pass
    return str(value)


def dumps(payload: Any) -> str:
    return json.dumps(json_safe(payload), ensure_ascii=False, indent=2) + "\n"


def format_bytes(value: Any) -> str:
    number = _positive_int(value)
    if number is None:
        return "нет замера"
    if number >= 1024 ** 3:
        text = f"{number / 1024 ** 3:.2f}".replace(".", ",")
        return f"{text} ГиБ"
    text = f"{number / 1024 ** 2:.0f}"
    return f"{text} МиБ"


def format_seconds(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "нет замера"
    text = f"{float(value):.2f}".replace(".", ",")
    return f"{text} с"


def format_tps(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "нет замера"
    text = f"{float(value):.1f}".replace(".", ",")
    return f"{text} ток/с"


def memory_bytes(row: dict[str, Any]) -> int | None:
    """Меньше лучше. Сначала пик RSS процессов, если его нет - size из /api/ps."""
    rss = _positive_int(row.get("peak_rss_bytes"))
    if rss is not None:
        return rss
    return _positive_int(row.get("ps_size_bytes"))


def cap_bytes(row: dict[str, Any]) -> int | None:
    """Для потолка берём большее из известных чисел, чтобы не пропустить раздутый процесс."""
    found = [item for item in (_positive_int(row.get("peak_rss_bytes")), _positive_int(row.get("ps_size_bytes"))) if item]
    if not found:
        return None
    return max(found)
