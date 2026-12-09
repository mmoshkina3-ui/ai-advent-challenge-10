"""Локальный RAG: поиск дня 23, ответ через Ollama, схема и ограниченный ретрай.

Облако этот модуль не вызывает. Переформулировка по умолчанию выключена:
day23/rewrite.py сам в сеть не ходит, но day23/agent.py и day24/agent.py
отправляют её промпт в DeepSeek. Включить локальную можно флагом rewrite=True,
тогда строка уходит в ту же Ollama.
"""

from __future__ import annotations

import os
from typing import Any

import bridge
from context import ContextPack, compress_with_model, copy_hits, pack_context
from ollama import Generation, LocalChat
from prompts import build_messages, retry_note
from schema import ANSWER_SCHEMA, context_fit, validate_answer
from settings import (
    DEFAULT_INDEX,
    DEFAULT_MODE,
    MAX_ATTEMPTS,
    WEAK_CONTEXT_THRESHOLD,
)


def load_local_env() -> None:
    """Подхватывает .env, но никуда ключ не отправляет."""
    import paths

    candidates = [
        paths.ROOT / ".env",
        paths.DAY24 / ".env",
        paths.DAY23 / ".env",
        paths.DAY22 / ".env",
        paths.REPO / "day02" / ".env",
        paths.DAY21 / ".env",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "да"}


def env_int(name: str) -> int | None:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


class LocalAgent:
    def __init__(
        self,
        chat: LocalChat,
        retriever: Any | None = None,
        *,
        strategy: str = "full",
        mode: str = DEFAULT_MODE,
        index_name: str = DEFAULT_INDEX,
        rewrite: bool = False,
        compress_model: bool = False,
        max_attempts: int = MAX_ATTEMPTS,
        threshold: float = WEAK_CONTEXT_THRESHOLD,
        expect_backend: str = "ollama",
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts должен быть >= 1")
        self.chat = chat
        self.retriever = retriever
        self.strategy = strategy
        self.mode = mode
        self.index_name = index_name
        self.rewrite = rewrite
        self.compress_model = compress_model
        self.max_attempts = max_attempts
        self.threshold = threshold
        self.expect_backend = expect_backend

    def rewrite_query(self, question: str) -> str:
        """Переформулировка только через локальный chat. Облачный клиент сюда не передаётся."""
        rewrite = bridge.load_rewrite()
        messages = rewrite.build_rewrite_messages(question)
        generated = self.chat.complete(messages, schema=None, json_mode=False)
        if generated.backend != "ollama":
            raise RuntimeError("Переформулировка в локальном режиме должна идти в Ollama")
        return rewrite.parse_rewrite(generated.content, question)

    def retrieve(self, question: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        if self.retriever is None:
            raise RuntimeError("Для поиска нужен retriever")
        rewritten = self.rewrite_query(question) if self.rewrite else None
        result = self.retriever.retrieve(question, rewritten_query=rewritten, mode=self.mode)
        hits = copy_hits(list(result.hits))
        meta = {
            "search_query": getattr(result, "search_query", question),
            "rewritten_query": getattr(result, "rewritten_query", rewritten),
            "mode": getattr(result, "mode", self.mode),
            "index_name": getattr(result, "index_name", self.index_name),
            "k": len(hits),
            "dropped": getattr(result, "dropped", None),
            "rewrite_enabled": self.rewrite,
        }
        return hits, meta

    def _weak(self, hits: list[dict[str, Any]]) -> bool:
        refuse = bridge.load_core()["refuse"]
        return bool(refuse.context_is_weak(hits, self.threshold))

    def _pack(self, hits: list[dict[str, Any]], question: str) -> ContextPack:
        if self.compress_model and self.strategy == "summary":
            def _complete(messages: list[dict[str, str]]) -> str:
                generated = self.chat.complete(messages, schema=None, json_mode=True)
                if generated.backend != "ollama":
                    raise RuntimeError("Сжатие в локальном режиме должно идти в Ollama")
                return generated.content

            return compress_with_model(hits, question, _complete)
        num_ctx = self.chat.num_ctx or 4096
        return pack_context(hits, question, self.strategy, num_ctx=num_ctx)

    def answer_from_hits(
        self,
        question: str,
        hits: list[dict[str, Any]],
        *,
        search_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rows = copy_hits(hits)
        weak = self._weak(rows)
        meta = dict(search_meta or {})
        if weak:
            refusal = bridge.load_core()["refuse"].refusal_payload()
            return {
                "question": question,
                "answer": refusal["answer"],
                "unknown": True,
                "sources": [],
                "quotes": [],
                "raw": refusal["answer"],
                "hits": rows,
                "weak_context": True,
                "refused_by_threshold": True,
                "model_called": False,
                "format_ok": True,
                "format_attempts": 0,
                "format_retries": 0,
                "format_errors": [],
                "attempts": [],
                "context": {"strategy": self.strategy, "char_count": 0, "chunk_ids": [], "sentence_count": 0},
                "fits_context": "skipped",
                "prompt_eval_count": None,
                "eval_count": None,
                "num_ctx": self.chat.num_ctx,
                "latency_sec": 0.0,
                "backend": getattr(self.chat, "backend", ""),
                "model": getattr(self.chat, "model", ""),
                "search": meta,
            }
        pack = self._pack(rows, question)
        messages = build_messages(question, pack.text, pack.strategy)
        attempts: list[dict[str, Any]] = []
        errors: list[str] = []
        parsed: dict[str, Any] | None = None
        last_raw = ""
        for attempt in range(1, self.max_attempts + 1):
            outgoing = list(messages)
            if errors:
                excerpt = last_raw[:1500]
                outgoing = messages + [
                    {"role": "assistant", "content": excerpt},
                    {"role": "user", "content": retry_note(errors)},
                ]
            generated: Generation = self.chat.complete(outgoing, schema=ANSWER_SCHEMA, json_mode=True)
            if self.expect_backend and generated.backend != self.expect_backend:
                raise RuntimeError(
                    f"Ожидался backend {self.expect_backend}, пришёл {generated.backend}"
                )
            last_raw = generated.content
            parsed, errors = validate_answer(last_raw, rows)
            attempts.append(
                {
                    "attempt": attempt,
                    "format_ok": not errors,
                    "errors": list(errors),
                    "prompt_eval_count": generated.prompt_eval_count,
                    "eval_count": generated.eval_count,
                    "latency_sec": round(generated.latency_sec, 4),
                    "format_mode": generated.format_mode,
                    "done_reason": generated.done_reason,
                    "load_seconds": generated.load_seconds,
                    "fits_context": context_fit(generated.prompt_eval_count, self.chat.num_ctx),
                    "backend": generated.backend,
                }
            )
            if not errors:
                break
        accepted = parsed
        unknown = bool(accepted.get("unknown")) if isinstance(accepted, dict) and isinstance(accepted.get("unknown"), bool) else False
        answer = str(accepted.get("answer") or "") if isinstance(accepted, dict) else ""
        sources = list(accepted.get("sources") or []) if isinstance(accepted, dict) else []
        quotes = list(accepted.get("quotes") or []) if isinstance(accepted, dict) else []
        first = attempts[0] if attempts else {}
        return {
            "question": question,
            "answer": answer,
            "unknown": unknown,
            "sources": sources,
            "quotes": quotes,
            "raw": last_raw,
            "hits": rows,
            "weak_context": False,
            "refused_by_threshold": False,
            "model_called": True,
            "format_ok": not errors,
            "format_attempts": len(attempts),
            "format_retries": max(0, len(attempts) - 1),
            "format_errors": list(errors),
            "attempts": attempts,
            "context": pack.as_dict(),
            "fits_context": first.get("fits_context") or "unknown",
            "prompt_eval_count": first.get("prompt_eval_count"),
            "eval_count": first.get("eval_count"),
            "num_ctx": self.chat.num_ctx,
            "latency_sec": round(sum(float(item["latency_sec"]) for item in attempts), 4),
            "backend": getattr(self.chat, "backend", ""),
            "model": getattr(self.chat, "model", ""),
            "search": meta,
        }

    def ask(self, question: str) -> dict[str, Any]:
        hits, meta = self.retrieve(question)
        return self.answer_from_hits(question, hits, search_meta=meta)
