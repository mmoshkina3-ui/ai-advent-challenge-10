"""День 24. Grounded RAG: ответ, источники, дословные цитаты и отказ при слабом контексте."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from parse import ParsedAnswer, parse_response
from refuse import context_is_weak, refusal_payload
from search import (
    hits_module,
    load_day23,
    load_embedder,
    load_env,
    load_index,
    open_retriever,
    rewrite_module,
)
from settings import (
    API_URL,
    CHAT_MODEL,
    CHAT_TEMPERATURE,
    DEFAULT_INDEX,
    DEFAULT_MODE,
    MAX_RETRIES,
    REFUSAL_ANSWER,
    REQUEST_TIMEOUT,
    WEAK_CONTEXT_THRESHOLD,
)

SYSTEM_GROUNDED = (
    "Ты отвечаешь только по переданным фрагментам документов (чанкам). "
    "Верни строго один JSON-объект с полями answer, sources и quotes. "
    "sources — список объектов с полями source, section, chunk_id. "
    "quotes — список объектов с полями text, chunk_id, source. "
    "Цитата (quotes[].text) должна быть дословной выдержкой из поля text указанного чанка: "
    "копируй символы как есть, не перефразируй, не сокращай середину многоточием и не править формулировку. "
    "Каждый факт ответа должен подтверждаться хотя бы одной такой цитатой. "
    "Точные имена, маркеры, коды ошибок, номера версий и числа копируй в answer дословно. "
    "Не выдумывай факты, которых нет в чанках. "
    "Если в чанках нет ответа на вопрос, в answer напиши, что не знаешь, и попроси уточнить вопрос "
    "или указать документ. В этом случае не сочиняй значение, quotes может быть пустым."
)


def load_settings() -> tuple[str, str]:
    load_env()
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key or api_key == "сюда_ключ":
        raise SystemExit(
            "Нет ключа. Задай DEEPSEEK_API_KEY в окружении или положи в "
            "day24/.env, day23/.env, day22/.env или day02/.env."
        )
    return api_key, os.environ.get("LLM_MODEL") or CHAT_MODEL


def format_hit(hit: Any, index: int) -> str:
    if isinstance(hit, dict):
        chunk_id = hit.get("chunk_id") or ""
        source = hit.get("source") or ""
        title = hit.get("title") or ""
        section = hit.get("section") or ""
        score = hit.get("score")
        text = hit.get("text") or hit.get("preview") or ""
    else:
        chunk_id = getattr(hit, "chunk_id", "")
        source = getattr(hit, "source", "")
        title = getattr(hit, "title", "")
        section = getattr(hit, "section", "")
        score = getattr(hit, "score", None)
        text = getattr(hit, "text", "")
    score_text = "" if score is None else f" score={round(float(score), 4)}"
    header = (
        f"[{index}] chunk_id={chunk_id} source={source} "
        f"title={title} section={section}{score_text}"
    )
    return f"{header}\n{text}".rstrip()


def build_context(hits: list[Any]) -> str:
    if not hits:
        return "(чанков нет)"
    return "\n\n".join(format_hit(hit, index) for index, hit in enumerate(hits, start=1))


def build_grounded_messages(question: str, hits: list[Any]) -> list[dict[str, str]]:
    context = build_context(hits)
    user = (
        "Ниже фрагменты документов с метаданными source, title, section и chunk_id.\n\n"
        f"{context}\n\n"
        f"Вопрос: {question}\n\n"
        "Верни JSON вида "
        '{"answer": "...", "sources": [{"source": "...", "section": "...", "chunk_id": "..."}], '
        '"quotes": [{"text": "...", "chunk_id": "...", "source": "..."}]}. '
        "Цитаты копируй дословно из поля text чанка. "
        "Если ответа в фрагментах нет, напиши в answer, что не знаешь, и попроси уточнение."
    )
    return [
        {"role": "system", "content": SYSTEM_GROUNDED},
        {"role": "user", "content": user},
    ]


def payload_for_print(payload: dict | None) -> dict:
    if not payload:
        return {}
    data = json.loads(json.dumps(payload, ensure_ascii=False))
    data.pop("api_key", None)
    data.pop("Authorization", None)
    return data


class ChatClient:
    """Вызов chat/completions. Ключ не печатается и в объект ответа не кладётся."""

    def __init__(
        self,
        api_key: str,
        model: str,
        temperature: float = CHAT_TEMPERATURE,
        *,
        json_object: bool = True,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.json_object = json_object
        self.last_payload: dict | None = None

    def complete(self, messages: list[dict[str, str]]) -> str:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
        if self.json_object:
            payload["response_format"] = {"type": "json_object"}
        self.last_payload = payload
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            API_URL,
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        last_error = ""
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT) as response:
                    raw = response.read().decode("utf-8")
                data = json.loads(raw)
                return (
                    data.get("choices", [{}])[0]
                    .get("message", {})
                    .get("content", "")
                    or ""
                ).strip()
            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")[:400]
                last_error = f"HTTP {error.code}: {detail}"
                if error.code == 429 and attempt < MAX_RETRIES:
                    time.sleep(2 * attempt)
                    continue
                raise RuntimeError(last_error) from error
            except urllib.error.URLError as error:
                last_error = str(error.reason if hasattr(error, "reason") else error)
                if attempt < MAX_RETRIES:
                    time.sleep(2 * attempt)
                    continue
                raise RuntimeError(last_error) from error
        raise RuntimeError(last_error or "не удалось вызвать модель")


class GroundedAgent:
    """Полный пайплайн дня 23, затем структурированный ответ или отказ без вызова модели."""

    def __init__(
        self,
        chat: ChatClient,
        retriever: Any | None = None,
        *,
        strategy: str = DEFAULT_INDEX,
        mode: str = DEFAULT_MODE,
        threshold: float = WEAK_CONTEXT_THRESHOLD,
    ) -> None:
        self.chat = chat
        self.retriever = retriever
        self.strategy = strategy
        self.mode = mode
        self.threshold = threshold
        self.last_payload: dict | None = None
        self.last_rewrite_payload: dict | None = None

    def rewrite_query(self, question: str) -> str:
        rewrite = rewrite_module()
        messages = rewrite.build_rewrite_messages(question)
        # Переформулировка — обычный текст, не JSON-объект.
        previous = self.chat.json_object
        self.chat.json_object = False
        try:
            raw = self.chat.complete(messages)
        finally:
            self.chat.json_object = previous
        self.last_rewrite_payload = payload_for_print(getattr(self.chat, "last_payload", None))
        return rewrite.parse_rewrite(raw, question)

    def retrieve(
        self,
        question: str,
        *,
        mode: str | None = None,
        rewritten_query: str | None = None,
    ) -> Any:
        if self.retriever is None:
            raise RuntimeError("Для поиска нужен retriever")
        chosen = mode or self.mode
        rewritten = rewritten_query
        if chosen in {"rewrite", "full"} and rewritten is None:
            rewritten = self.rewrite_query(question)
        return self.retriever.retrieve(question, rewritten_query=rewritten, mode=chosen)

    def ask(
        self,
        question: str,
        *,
        mode: str | None = None,
        rewritten_query: str | None = None,
        retrieve_only: bool = False,
    ) -> dict[str, Any]:
        chosen = mode or self.mode
        result = self.retrieve(question, mode=chosen, rewritten_query=rewritten_query)
        hits = list(result.hits)
        weak = context_is_weak(hits, self.threshold)
        messages = build_grounded_messages(question, hits)
        parsed = ParsedAnswer(answer="", format="empty")
        answer = ""
        request_body: dict | None = None
        model_called = False
        refused_by_threshold = False
        if retrieve_only:
            pass
        elif weak:
            refused_by_threshold = True
            parsed = ParsedAnswer(answer=REFUSAL_ANSWER, raw=REFUSAL_ANSWER, format="threshold")
            answer = REFUSAL_ANSWER
        else:
            raw = self.chat.complete(messages)
            model_called = True
            request_body = payload_for_print(getattr(self.chat, "last_payload", None))
            self.last_payload = request_body
            parsed = parse_response(raw)
            answer = parsed.answer
        slim = hits_module().slim_hits
        as_dict = hits_module().RankedHit
        packed_hits = []
        for hit in hits:
            if isinstance(hit, as_dict):
                packed_hits.append(hit.as_dict())
            elif isinstance(hit, dict):
                packed_hits.append(hit)
            else:
                packed_hits.append(slim([hit])[0] if hasattr(hit, "chunk_id") else hit)
        payload = {
            "question": question,
            "search_query": result.search_query,
            "rewritten_query": result.rewritten_query,
            "mode": result.mode,
            "strategy": result.index_name or self.strategy,
            "k": len(hits),
            "k_before": result.k_before,
            "k_after": result.k_after,
            "score_threshold": result.score_threshold,
            "weak_context_threshold": self.threshold,
            "weak_context": weak,
            "dropped": result.dropped,
            "hits": packed_hits,
            "messages": messages,
            "answer": answer,
            "sources": [item.as_dict() for item in parsed.sources],
            "quotes": [item.as_dict() for item in parsed.quotes],
            "parsed": parsed.as_dict(),
            "raw": parsed.raw,
            "request_body": request_body,
            "rewrite_request": self.last_rewrite_payload,
            "model_called": model_called,
            "refused_by_threshold": refused_by_threshold,
        }
        if refused_by_threshold:
            payload.update({key: value for key, value in refusal_payload().items() if key != "answer"})
            payload["answer"] = answer
            payload["sources"] = []
            payload["quotes"] = []
        return payload


def open_agent(
    *,
    api_key: str | None = None,
    model: str | None = None,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: Any = None,
    embedder: Any = None,
    retriever: Any = None,
    threshold: float = WEAK_CONTEXT_THRESHOLD,
) -> GroundedAgent:
    load_day23()
    if api_key is None or model is None:
        loaded_key, loaded_model = load_settings()
        api_key = api_key or loaded_key
        model = model or loaded_model
    chat = ChatClient(api_key, model)
    loaded = retriever or open_retriever(
        strategy=strategy,
        mode=mode,
        index=index,
        embedder=embedder,
    )
    return GroundedAgent(
        chat,
        retriever=loaded,
        strategy=strategy,
        mode=mode,
        threshold=threshold,
    )


__all__ = [
    "ChatClient",
    "GroundedAgent",
    "SYSTEM_GROUNDED",
    "build_context",
    "build_grounded_messages",
    "format_hit",
    "load_embedder",
    "load_index",
    "load_settings",
    "open_agent",
    "open_retriever",
    "payload_for_print",
]
