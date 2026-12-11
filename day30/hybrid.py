"""Гибридный ответ: правило в policy.py, проверка в verify.py, потом вызов."""

from __future__ import annotations

import json
from typing import Any, Callable

from clients import Generation, scrub
from cost import cost_usd, estimate_cost_usd
from policy import Decision, banner, decide
from prompts import build_messages, format_hits
from questions import spec_for_text
from verify import Verdict, verify

Retriever = Callable[[str], list[dict[str, Any]]]


def _synthetic_hit(spec: dict[str, Any]) -> list[dict[str, Any]]:
    document = str(spec.get("document") or "")
    if not document:
        return []
    return [
        {
            "chunk_id": f"day30:{spec.get('id')}",
            "source": f"day30/journal/{spec.get('id')}",
            "section": "журнал",
            "text": document,
        }
    ]


def resolve_hits(
    spec: dict[str, Any],
    hits: list[dict[str, Any]] | None,
    retriever: Retriever | None,
) -> list[dict[str, Any]]:
    if spec.get("document") and not spec.get("needs_corpus"):
        return _synthetic_hit(spec)
    if hits is not None:
        return list(hits)
    if spec.get("needs_corpus") and retriever is not None:
        found = retriever(str(spec.get("search_text") or spec.get("text") or ""))
        return list(found or [])
    return []


def prompt_volume(messages: list[dict[str, str]]) -> tuple[int, int]:
    blob = "\n".join(item.get("content") or "" for item in messages)
    return len(blob), len(blob.encode("utf-8"))


def build_notice(
    decision: Decision,
    *,
    verify_ok: bool,
    used: str,
    cloud_failed_closed: bool,
) -> str:
    if cloud_failed_closed:
        return (
            "Облако не ответило, запрос до него не дошёл. "
            "Показан ответ локальной модели. Сейчас работает только локальная часть."
        )
    if decision.reason == "private":
        head = "Сейчас офлайн. " if not decision.network_up else ""
        if verify_ok:
            return (
                head
                + "В запросе есть личные или внутренние данные. Он остался на устройстве. "
                + "Проверка пройдена, облако не вызывалось."
            )
        return (
            head
            + "В запросе есть личные или внутренние данные. Он остался на устройстве. "
            + "Проверка не пройдена, но в облако такой запрос не уходит."
        )
    if decision.plan == "cloud_direct" and used == "cloud":
        return (
            "Запрос длинный или сложный, личных данных в нём нет, сеть есть. "
            "Он сразу ушёл в облако через сервер. Локальная модель его не считала."
        )
    if decision.plan == "local_only_offline" or not decision.network_up:
        if decision.would_prefer_cloud:
            return (
                "Сейчас офлайн, работает только локальная модель. "
                "По правилу этот запрос ушёл бы в облако: он длинный или сложный. "
                "Облако было бы нужно, но сети нет."
            )
        if verify_ok:
            return (
                "Сейчас офлайн, работает только локальная модель. "
                "Запрос простой, проверка пройдена, облако не требовалось."
            )
        return (
            "Сейчас офлайн, работает только локальная модель. "
            "Проверка не пройдена, облако было бы нужно, но сети нет."
        )
    if used == "local" and verify_ok:
        return "Запрос сначала обработан локальной моделью. Проверка пройдена, в облако он не уходил."
    if used == "cloud":
        return "Локальная модель не прошла проверку. Запрос ушёл в облако через сервер."
    return "Показан ответ локальной модели."


class HybridEngine:
    def __init__(
        self,
        local: Any,
        cloud: Any | None,
        *,
        network_up: bool,
        key_loaded: bool,
        retriever: Retriever | None = None,
        secret: str = "",
    ) -> None:
        self.local = local
        self.cloud = cloud
        self.network_up = network_up
        self.key_loaded = key_loaded
        self.retriever = retriever
        self.secret = secret

    def effective_network(self) -> bool:
        return bool(self.network_up and self.key_loaded and self.cloud is not None)

    def ask_text(self, text: str, *, hits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return self.run(spec_for_text(text), hits=hits)

    def run(self, spec: dict[str, Any], *, hits: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        text = str(spec.get("text") or "")
        online = self.effective_network()
        decision = decide(text, network_up=online)
        rows = resolve_hits(spec, hits, self.retriever)
        context = "" if spec.get("task") == "math" else format_hits(rows)
        messages = build_messages(text, context, math=spec.get("task") == "math")
        chars, nbytes = prompt_volume(messages)

        local_gen: Generation | None = None
        cloud_gen: Generation | None = None
        local_verdict: Verdict | None = None
        final_verdict: Verdict | None = None
        used = "local"
        cloud_failed_closed = False

        def call_local() -> tuple[Generation, Verdict]:
            try:
                generated = self.local.complete(messages)
            except Exception as error:  # noqa: BLE001
                generated = Generation(content="", backend="ollama", error=scrub(str(error), self.secret))
            verdict = verify(generated.content, spec, rows, done_reason=generated.done_reason)
            if generated.error and not generated.content:
                verdict = Verdict(False, [f"локальная модель не ответила: {generated.error}"], "", None, None)
            return generated, verdict

        def call_cloud() -> Generation:
            if self.cloud is None:
                return Generation(content="", backend="deepseek", error="облачный клиент не создан", sent=False)
            try:
                return self.cloud.complete(messages)
            except Exception as error:  # noqa: BLE001
                return Generation(
                    content="",
                    backend="deepseek",
                    error=scrub(str(error), self.secret),
                    sent=False,
                )

        if decision.plan == "cloud_direct":
            cloud_gen = call_cloud()
            if cloud_gen.sent:
                final_verdict = verify(cloud_gen.content, spec, rows, done_reason=cloud_gen.done_reason)
                if cloud_gen.error and not cloud_gen.content:
                    final_verdict = Verdict(False, [f"облако не ответило: {cloud_gen.error}"], "", None, None)
                used = "cloud"
            else:
                cloud_failed_closed = True
                local_gen, local_verdict = call_local()
                final_verdict = local_verdict
                used = "local"
        else:
            local_gen, local_verdict = call_local()
            if local_verdict.ok or not decision.cloud_allowed:
                final_verdict = local_verdict
                used = "local"
            else:
                cloud_gen = call_cloud()
                if cloud_gen.sent:
                    final_verdict = verify(cloud_gen.content, spec, rows, done_reason=cloud_gen.done_reason)
                    if cloud_gen.error and not cloud_gen.content:
                        final_verdict = Verdict(False, [f"облако не ответило: {cloud_gen.error}"], "", None, None)
                    used = "cloud"
                else:
                    cloud_failed_closed = True
                    final_verdict = local_verdict
                    used = "local"

        assert final_verdict is not None
        cloud_called = bool(cloud_gen is not None and cloud_gen.sent)
        local_called = local_gen is not None
        stayed = not cloud_called
        output_tokens = local_gen.eval_count if local_gen is not None else None
        estimate = estimate_cost_usd(chars, output_tokens) if stayed else None
        cloud_cost = cost_usd(cloud_gen.usage) if cloud_gen is not None and cloud_called else None
        if cloud_called and cloud_cost is None and cloud_gen is not None and not cloud_gen.usage:
            cloud_cost = None
        notice = build_notice(
            decision,
            verify_ok=final_verdict.ok,
            used=used,
            cloud_failed_closed=cloud_failed_closed,
        )
        if not self.key_loaded and self.network_up:
            notice = notice.replace(
                "Сейчас офлайн, работает только локальная модель.",
                "Ключ облака на сервере не найден, работает только локальная модель.",
            )
            notice = notice.replace("Сейчас офлайн. ", "Ключ облака на сервере не найден. ")
        answer = scrub(final_verdict.answer, self.secret)
        notice = scrub(notice, self.secret)
        errors = [scrub(item, self.secret) for item in final_verdict.errors]
        mode = "онлайн" if online else "офлайн"
        where = "облако" if used == "cloud" else "локально"
        user_visible = {
            "mode": mode,
            "mode_text": banner(network_up=online, key_loaded=self.key_loaded),
            "route": decision.route_text,
            "where": where,
            "check": "проверка пройдена" if final_verdict.ok else "проверка не пройдена",
            "notice": notice,
            "answer": answer,
        }
        latency = 0.0
        if local_gen is not None:
            latency += local_gen.latency_sec
        if cloud_gen is not None and cloud_called:
            latency += cloud_gen.latency_sec
        return {
            "id": spec.get("id"),
            "title": spec.get("title"),
            "bucket": spec.get("bucket"),
            "plan": decision.plan,
            "reason": decision.reason,
            "private": decision.private,
            "long": decision.long,
            "complex": decision.complex,
            "would_prefer_cloud": decision.would_prefer_cloud,
            "private_hits": list(decision.private_hits),
            "network_up": online,
            "local_called": local_called,
            "cloud_called": cloud_called,
            "used": used,
            "verify_ok": final_verdict.ok,
            "verify_errors": errors,
            "local_verify_ok": None if local_verdict is None else local_verdict.ok,
            "answer": answer,
            "notice": notice,
            "user_visible": user_visible,
            "prompt_chars": chars,
            "prompt_bytes": nbytes,
            "stayed_chars": chars if stayed else 0,
            "stayed_bytes": nbytes if stayed else 0,
            "cloud_cost_usd": cloud_cost,
            "cloud_usage": dict(cloud_gen.usage) if cloud_gen and cloud_gen.usage else None,
            "estimate_cost_usd": None if estimate is None else estimate["usd"],
            "estimate_prompt_tokens": None if estimate is None else estimate["prompt_tokens"],
            "estimate_output_tokens": None if estimate is None else estimate["output_tokens"],
            "estimate_output_measured": None if estimate is None else estimate["output_measured"],
            "latency_sec": round(latency, 4),
            "error": scrub((cloud_gen.error if cloud_gen and used == "cloud" else "") or (local_gen.error if local_gen else ""), self.secret),
            "text_chars": len(text),
        }


def public_json(payload: Any, secret: str) -> str:
    raw = json.dumps(payload, ensure_ascii=False)
    return scrub(raw, secret)
