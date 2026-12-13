"""Четыре способа ответить. Оценка сюда не входит: её вызывает runner.

Спека вопроса (must, expected, evidence) в этот модуль не передаётся
и в промпт не попадает. Решается только по тексту модели и тексту чанков.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from bridge import core, load_day29
from prompts import (
    REFUSAL_RETRY,
    answer_from_quote_messages,
    plain_messages,
    quote_messages,
    quote_retry_messages,
)
from settings import ANSWER_PREDICT, NO_QUOTE, PLAIN_PREDICT, QUOTE_PREDICT, TOP_K

_MIN_QUOTE = 8


@contextmanager
def predict_limit(chat: Any, limit: int) -> Iterator[None]:
    if not hasattr(chat, "num_predict"):
        yield
        return
    previous = chat.num_predict
    chat.num_predict = limit
    try:
        yield
    finally:
        chat.num_predict = previous


def call_count(chat: Any) -> int:
    calls = getattr(chat, "calls", None)
    if isinstance(calls, list):
        return len(calls)
    traces = getattr(chat, "traces", None)
    if isinstance(traces, list):
        return len(traces)
    return 0


def _latency(generated: Any) -> float:
    value = getattr(generated, "latency_sec", 0.0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    return float(value)


def _num_ctx(chat: Any) -> int:
    value = getattr(chat, "num_ctx", None)
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 4096


def _is_refusal(answer: str) -> bool:
    return bool(core()["refuse"].is_refusal(answer))


def _is_weak(hits: list[dict[str, Any]]) -> bool:
    return bool(core()["refuse"].context_is_weak(hits))


def _copy(hits: list[Any]) -> list[dict[str, Any]]:
    return load_day29()["context"].copy_hits(hits)


def _pack(hits: list[dict[str, Any]], question: str, chat: Any) -> str:
    packed = load_day29()["context"].pack_context(hits, question, "full", num_ctx=_num_ctx(chat))
    return packed.text


def _chunk_ids(hits: list[dict[str, Any]]) -> list[str]:
    return [str(hit.get("chunk_id") or "") for hit in hits]


def answer_text(raw: str) -> str:
    """Если модель всё же вернула JSON, в оценку берётся поле answer, не весь объект."""
    text = (raw or "").strip()
    data = load_day29()["schema"].extract_object(text)
    if isinstance(data, dict):
        inner = data.get("answer")
        if isinstance(inner, str) and inner.strip():
            return inner.strip()
    return text


def _result(
    question: str,
    hits: list[dict[str, Any]],
    answer: str,
    *,
    raw: str,
    sources: list[Any] | None = None,
    quotes: list[Any] | None = None,
    model_called: bool,
    refused_by_threshold: bool,
    weak: bool,
    latency: float,
    format_ok: bool,
    schema_used: bool,
) -> dict[str, Any]:
    return {
        "question": question,
        "answer": answer,
        "unknown": _is_refusal(answer) or refused_by_threshold,
        "sources": list(sources or []),
        "quotes": list(quotes or []),
        "raw": raw,
        "hits": hits,
        "weak_context": weak,
        "refused_by_threshold": refused_by_threshold,
        "model_called": model_called,
        "format_ok": format_ok,
        "format_attempts": 0,
        "format_retries": 0,
        "format_errors": [],
        "latency_sec": round(latency, 4),
        "schema_used": schema_used,
        "backend": "ollama",
    }


def _threshold(question: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    payload = core()["refuse"].refusal_payload()
    return _result(
        question,
        hits,
        str(payload["answer"]),
        raw=str(payload["answer"]),
        model_called=False,
        refused_by_threshold=True,
        weak=True,
        latency=0.0,
        format_ok=True,
        schema_used=False,
    )


def _should_retry(result: dict[str, Any]) -> bool:
    if result.get("refused_by_threshold") or result.get("weak_context"):
        return False
    if not result.get("model_called"):
        return False
    if not result.get("hits"):
        return False
    if _is_refusal(str(result.get("answer") or "")):
        return True
    return result.get("unknown") is True


def _from_parsed(
    question: str,
    parsed: dict[str, Any],
    raw: str,
    hits: list[dict[str, Any]],
    latency: float,
) -> dict[str, Any]:
    answer = str(parsed.get("answer") or "")
    unknown = parsed.get("unknown")
    if not isinstance(unknown, bool):
        unknown = _is_refusal(answer)
    result = _result(
        question,
        hits,
        answer,
        raw=raw,
        sources=list(parsed.get("sources") or []),
        quotes=list(parsed.get("quotes") or []),
        model_called=True,
        refused_by_threshold=False,
        weak=False,
        latency=latency,
        format_ok=True,
        schema_used=True,
    )
    result["unknown"] = unknown or _is_refusal(answer)
    return result


def run_json(chat: Any, question: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    """Агент дня 28: схема, цитаты, до трёх попыток формата. Повтора отказа нет."""
    agent = load_day29()["runner"].make_local_agent(chat, None)
    result = agent.answer_from_hits(question, hits, search_meta={})
    result["schema_used"] = True
    return result


def run_retry(chat: Any, question: str, hits: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    result = run_json(chat, question, hits)
    meta = {"refusal_retry": False, "retry_kept": False, "schema_used": True}
    if not _should_retry(result):
        return result, meta
    packed = _pack(hits, question, chat)
    messages = load_day29()["prompts28"].build_messages(question, packed, "full")
    messages.append({"role": "assistant", "content": str(result.get("raw") or "")[:1500]})
    messages.append({"role": "user", "content": REFUSAL_RETRY})
    schema = load_day29()["schema"].ANSWER_SCHEMA
    generated = chat.complete(messages, schema=schema, json_mode=True)
    meta["refusal_retry"] = True
    latency = float(result.get("latency_sec") or 0.0) + _latency(generated)
    parsed, errors = load_day29()["schema"].validate_answer(generated.content, hits)
    if errors or not isinstance(parsed, dict):
        result["latency_sec"] = round(latency, 4)
        result["retry_format_errors"] = list(errors)
        return result, meta
    replaced = _from_parsed(question, parsed, generated.content, hits, latency)
    replaced["format_attempts"] = int(result.get("format_attempts") or 0) + 1
    meta["retry_kept"] = True
    return replaced, meta


def run_plain(chat: Any, question: str, hits: list[dict[str, Any]]) -> dict[str, Any]:
    messages = plain_messages(question, _pack(hits, question, chat))
    with predict_limit(chat, PLAIN_PREDICT):
        generated = chat.complete(messages, schema=None, json_mode=False)
    text = answer_text(generated.content)
    return _result(
        question,
        hits,
        text,
        raw=generated.content,
        model_called=True,
        refused_by_threshold=False,
        weak=False,
        latency=_latency(generated),
        format_ok=bool(text.strip()),
        schema_used=False,
    )


def is_explicit_miss(text: str) -> bool:
    if _is_refusal(text):
        return True
    folded = " ".join((text or "").split()).upper().strip(".")
    if not folded:
        return False
    if folded == NO_QUOTE or folded.startswith(NO_QUOTE + " "):
        return True
    return NO_QUOTE in folded.split()


def _quote_candidates(text: str) -> list[str]:
    raw = (text or "").strip()
    found: list[str] = []

    def add(value: str) -> None:
        cleaned = value.strip().strip("\"'«»").strip()
        if cleaned and cleaned not in found:
            found.append(cleaned)

    add(raw)
    for line in raw.splitlines():
        add(line)
        if ":" in line:
            add(line.split(":", 1)[1])
    return found


def locate_verbatim(text: str, hits: list[dict[str, Any]]) -> tuple[str, dict[str, Any]] | None:
    """Первый кусок, который дословно лежит в чанке. Короткий обрывок не берём."""
    if is_explicit_miss(text):
        return None
    cite = core()["cite"]
    for candidate in _quote_candidates(text):
        if len(candidate) < _MIN_QUOTE:
            continue
        if candidate.upper().strip(".") == NO_QUOTE:
            continue
        for hit in hits:
            chunk = str(hit.get("text") or hit.get("preview") or "")
            if cite.quote_in_text(candidate, chunk):
                return candidate, hit
    return None


def _miss_result(question: str, hits: list[dict[str, Any]], raw: str, latency: float) -> dict[str, Any]:
    return _result(
        question,
        hits,
        "Не знаю.",
        raw=raw,
        model_called=True,
        refused_by_threshold=False,
        weak=False,
        latency=latency,
        format_ok=True,
        schema_used=False,
    )


def run_quote(chat: Any, question: str, hits: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    packed = _pack(hits, question, chat)
    with predict_limit(chat, QUOTE_PREDICT):
        first = chat.complete(quote_messages(question, packed), schema=None, json_mode=False)
    latency = _latency(first)
    located = locate_verbatim(first.content, hits)
    quote_calls = 1
    last_raw = first.content
    if located is None and not is_explicit_miss(first.content):
        with predict_limit(chat, QUOTE_PREDICT):
            second = chat.complete(
                quote_retry_messages(question, packed, first.content),
                schema=None,
                json_mode=False,
            )
        latency += _latency(second)
        quote_calls = 2
        last_raw = second.content
        located = locate_verbatim(second.content, hits)
    meta: dict[str, Any] = {
        "quote_found": located is not None,
        "quote_calls": quote_calls,
        "quote_chunk_id": "",
        "schema_used": False,
    }
    if located is None:
        return _miss_result(question, hits, last_raw, latency), meta
    quote, hit = located
    meta["quote_chunk_id"] = str(hit.get("chunk_id") or "")
    with predict_limit(chat, ANSWER_PREDICT):
        generated = chat.complete(answer_from_quote_messages(question, quote, hit), schema=None, json_mode=False)
    latency += _latency(generated)
    text = answer_text(generated.content) or "Не знаю."
    result = _result(
        question,
        hits,
        text,
        raw=generated.content,
        sources=[
            {
                "source": str(hit.get("source") or ""),
                "section": str(hit.get("section") or ""),
                "chunk_id": str(hit.get("chunk_id") or ""),
            }
        ],
        quotes=[
            {
                "text": quote,
                "chunk_id": str(hit.get("chunk_id") or ""),
                "source": str(hit.get("source") or ""),
            }
        ],
        model_called=True,
        refused_by_threshold=False,
        weak=False,
        latency=latency,
        format_ok=bool(text.strip()),
        schema_used=False,
    )
    return result, meta


def run_question(approach_id: str, question: str, hits: list[Any], chat: Any) -> dict[str, Any]:
    """Один вопрос одним способом. Возвращает result для оценки дня 28 и служебные поля."""
    rows = _copy(hits)
    before = call_count(chat)
    prompt_ids = _chunk_ids(rows)
    extra: dict[str, Any] = {
        "refusal_retry": False,
        "retry_kept": False,
        "quote_found": None,
        "quote_chunk_id": "",
        "schema_used": approach_id in {"retry-refuse", "top3"},
    }
    if _is_weak(rows):
        result = _threshold(question, rows)
        prompt_ids = []
    elif approach_id == "retry-refuse":
        result, meta = run_retry(chat, question, rows)
        extra.update(meta)
        prompt_ids = _chunk_ids(result.get("hits") or rows)
    elif approach_id == "plain":
        result = run_plain(chat, question, rows)
        extra["schema_used"] = False
    elif approach_id == "top3":
        # Порог слабого контекста считается по полной выдаче, как в дне 29.
        # Обрезка не должна сама включать отказ, если сильный хит был ниже третьего места:
        # в промпт его текст всё равно не попадает, меняется только служебный счёт.
        used = rows[:TOP_K]
        if used and _is_weak(used) and not _is_weak(rows):
            used = [dict(hit) for hit in used]
            used[0]["vector_score"] = 1.0
        result = run_json(chat, question, used)
        prompt_ids = _chunk_ids(used)
        extra["schema_used"] = True
    elif approach_id == "quote-then-answer":
        result, meta = run_quote(chat, question, rows)
        extra.update(meta)
        extra["schema_used"] = False
    else:
        known = "retry-refuse, plain, top3, quote-then-answer"
        raise ValueError(f"Неизвестный подход: {approach_id}. Известные: {known}.")
    extra["calls"] = call_count(chat) - before
    return {
        "result": result,
        "prompt_chunk_ids": prompt_ids,
        "extra": extra,
    }

