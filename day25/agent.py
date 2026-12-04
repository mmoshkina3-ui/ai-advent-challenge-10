"""Мини-чат с RAG: история, восстановление follow-up, источники и память задачи."""

from __future__ import annotations

from typing import Any, Callable

from followup import RestoredQuery, restore_question
from memory import TaskMemory
from session import ChatSession
from settings import DEFAULT_INDEX, DEFAULT_MODE, REFUSAL_ANSWER
from support import (
    day24_agent,
    day24_parse,
    day24_refuse,
    load_settings,
    open_retriever,
    payload_for_print,
    resolve_index_name,
)
from eval import slim_hits, sources_present

SYSTEM_CHAT = (
    "Ты ассистент учебного корпуса. Отвечай по переданным фрагментам документов (чанкам) "
    "и учитывай историю диалога и блок памяти задачи. "
    "Верни строго один JSON-объект с полями answer, sources и quotes. "
    "sources — список объектов с полями source, section, chunk_id. "
    "quotes — список объектов с полями text, chunk_id, source. "
    "Цитаты копируй дословно из поля text чанка. "
    "Точные имена, маркеры, коды ошибок, номера версий и числа копируй в answer дословно. "
    "Не выдумывай факты, которых нет в чанках. "
    "Если спрашивают цель диалога или что уже уточнено, опересь на блок памяти задачи "
    "и назови цель дословно. "
    "Если в чанках нет ответа на вопрос, в answer напиши, что не знаешь, и попроси уточнить. "
    "Источники указывай всегда: если контекст слабый или чанков нет, явно напиши, "
    "что источников нет или контекст слабый, и не прячь найденные source/chunk_id, если они есть."
)


def format_hit(hit: Any, index: int) -> str:
    agent_mod = day24_agent()
    return agent_mod.format_hit(hit, index)


def build_context(hits: list[Any]) -> str:
    if not hits:
        return "(чанков нет)"
    return "\n\n".join(format_hit(hit, index) for index, hit in enumerate(hits, start=1))


def build_chat_messages(
    question: str,
    restored: str,
    hits: list[Any],
    *,
    history: list[dict[str, Any]] | None = None,
    memory_block: str = "",
) -> list[dict[str, str]]:
    context = build_context(hits)
    history_lines: list[str] = []
    for item in (history or [])[-8:]:
        role = "пользователь" if item.get("role") == "user" else "ассистент"
        content = (item.get("content") or "").strip()
        if content:
            history_lines.append(f"{role}: {content}")
    history_text = "\n".join(history_lines) or "(истории пока нет)"
    memory_text = memory_block or "(память задачи пуста)"
    search_line = question if question == restored else f"{question}\nВосстановленный вопрос для поиска: {restored}"
    user = (
        f"{memory_text}\n\n"
        f"Краткая история диалога:\n{history_text}\n\n"
        "Ниже фрагменты документов с метаданными source, title, section и chunk_id.\n\n"
        f"{context}\n\n"
        f"Вопрос пользователя: {search_line}\n\n"
        "Верни JSON вида "
        '{"answer": "...", "sources": [{"source": "...", "section": "...", "chunk_id": "..."}], '
        '"quotes": [{"text": "...", "chunk_id": "...", "source": "..."}]}. '
        "Цитаты копируй дословно из поля text чанка. "
        "Если ответа в фрагментах нет, напиши в answer, что не знаешь, укажи, что контекст слабый "
        "или источников нет, и попроси уточнение. Найденные источники всё равно перечисли, если они есть."
    )
    return [
        {"role": "system", "content": SYSTEM_CHAT},
        {"role": "user", "content": user},
    ]


def format_sources(sources: list[dict[str, Any]], hits: list[Any] | None = None) -> str:
    lines: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    rows = list(sources or [])
    if not rows:
        for hit in slim_hits(hits or [], with_text=False):
            rows.append(
                {
                    "source": hit.get("source") or "",
                    "section": hit.get("section") or "",
                    "chunk_id": hit.get("chunk_id") or "",
                }
            )
    for item in rows:
        key = (
            str(item.get("source") or ""),
            str(item.get("section") or ""),
            str(item.get("chunk_id") or ""),
        )
        if key == ("", "", "") or key in seen:
            continue
        seen.add(key)
        source, section, chunk_id = key
        parts = [part for part in (source, section, chunk_id) if part]
        lines.append("- " + " · ".join(parts))
    if not lines:
        return "Источники: нет (контекст слабый или чанки не найдены)."
    return "Источники:\n" + "\n".join(lines)


def render_reply(answer: str, sources: list[dict[str, Any]], hits: list[Any], *, weak: bool) -> str:
    text = (answer or "").strip() or REFUSAL_ANSWER
    source_block = format_sources(sources, hits)
    if weak and "контекст" not in text.lower() and "источник" not in text.lower():
        text = text + " Контекст слабый или релевантных фрагментов недостаточно."
    if "источник" not in text.lower():
        return f"{text}\n\n{source_block}"
    if source_block not in text:
        return f"{text}\n\n{source_block}"
    return text


class ChatAgent:
    """Диалоговый агент: восстановление вопроса, RAG, источники, память задачи."""

    def __init__(
        self,
        chat: Any,
        retriever: Any | None = None,
        session: ChatSession | None = None,
        *,
        strategy: str = DEFAULT_INDEX,
        mode: str = DEFAULT_MODE,
        restore_fn: Callable[..., RestoredQuery] | None = None,
    ) -> None:
        self.chat = chat
        self.retriever = retriever
        self.session = session or ChatSession(index_name=resolve_index_name(strategy))
        self.strategy = resolve_index_name(strategy)
        self.mode = mode
        self.restore_fn = restore_fn or restore_question
        self.last_turn: dict[str, Any] | None = None

    @property
    def memory(self) -> TaskMemory:
        return self.session.memory

    def _complete(self, messages: list[dict[str, str]], *, json_object: bool) -> str:
        previous = getattr(self.chat, "json_object", True)
        if hasattr(self.chat, "json_object"):
            self.chat.json_object = json_object
        try:
            return self.chat.complete(messages)
        finally:
            if hasattr(self.chat, "json_object"):
                self.chat.json_object = previous

    def restore(self, question: str) -> RestoredQuery:
        def complete(messages: list[dict[str, str]]) -> str:
            return self._complete(messages, json_object=True)

        return self.restore_fn(question, self.session.history, complete)

    def retrieve(self, query: str) -> Any:
        if self.retriever is None:
            raise RuntimeError("Для поиска нужен retriever")
        return self.retriever.retrieve(query, mode=self.mode)

    def handle(self, text: str, *, compare: bool = True) -> dict[str, Any]:
        question = (text or "").strip()
        if not question:
            raise ValueError("Пустой вопрос")
        applied = self.memory.apply_user_message(question)
        restored = self.restore(question)
        raw_result = self.retrieve(question) if compare else None
        search_result = self.retrieve(restored.restored)
        hits = list(getattr(search_result, "hits", None) or [])
        raw_hits = list(getattr(raw_result, "hits", None) or []) if raw_result is not None else []
        refuse = day24_refuse()
        weak = refuse.context_is_weak(hits)
        parse = day24_parse()
        messages = build_chat_messages(
            question,
            restored.restored,
            hits,
            history=self.session.history,
            memory_block=self.memory.prompt_block(),
        )
        model_called = False
        request_body: dict | None = None
        if weak:
            parsed = parse.ParsedAnswer(answer=REFUSAL_ANSWER, raw=REFUSAL_ANSWER, format="threshold")
            answer = REFUSAL_ANSWER
        else:
            raw = self._complete(messages, json_object=True)
            model_called = True
            request_body = payload_for_print(getattr(self.chat, "last_payload", None))
            parsed = parse.parse_response(raw)
            answer = parsed.answer or REFUSAL_ANSWER
        sources = [item.as_dict() for item in parsed.sources]
        quotes = [item.as_dict() for item in parsed.quotes]
        packed_hits = slim_hits(hits)
        packed_raw = slim_hits(raw_hits)
        # При отказе источники не прячем: если чанки нашлись, показываем их.
        if not sources and packed_hits:
            sources = [
                {
                    "source": item.get("source") or "",
                    "section": item.get("section") or "",
                    "chunk_id": item.get("chunk_id") or "",
                }
                for item in packed_hits
            ]
        reply = render_reply(answer, sources, packed_hits, weak=weak)
        if restored.is_followup or restored.restored != question:
            self.memory.add_clarified(question, restored.restored)
        elif self.memory.goal and len(answer) <= 400:
            self.memory.add_clarified(question[:80], answer[:240])
        user_turn = {
            "role": "user",
            "content": question,
            "original": restored.original,
            "restored_question": restored.restored,
            "is_followup": restored.is_followup,
            "restore_source": restored.source,
        }
        assistant_turn = {
            "role": "assistant",
            "content": reply,
            "answer": answer,
            "sources": sources,
            "quotes": quotes,
            "hits": packed_hits,
            "raw_hits": packed_raw,
            "weak_context": weak,
            "model_called": model_called,
            "search_query": getattr(search_result, "search_query", restored.restored),
        }
        self.session.append(user_turn)
        self.session.append(assistant_turn)
        payload = {
            "session_id": self.session.id,
            "question": question,
            "original": restored.original,
            "restored_question": restored.restored,
            "is_followup": restored.is_followup,
            "restore_source": restored.source,
            "answer": answer,
            "reply": reply,
            "sources": sources,
            "quotes": quotes,
            "hits": packed_hits,
            "raw_hits": packed_raw,
            "weak_context": weak,
            "model_called": model_called,
            "has_sources": sources_present(sources, packed_hits) or "источник" in reply.lower(),
            "memory": self.memory.snapshot(),
            "memory_applied": applied,
            "messages": messages,
            "request_body": request_body,
            "index": self.strategy,
            "mode": self.mode,
        }
        self.last_turn = payload
        return payload


def open_chat_agent(
    *,
    api_key: str | None = None,
    model: str | None = None,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    session: ChatSession | None = None,
    retriever: Any = None,
    chat: Any = None,
    restore_fn: Callable[..., RestoredQuery] | None = None,
) -> ChatAgent:
    index_name = resolve_index_name(strategy)
    if chat is None:
        if api_key is None or model is None:
            loaded_key, loaded_model = load_settings()
            api_key = api_key or loaded_key
            model = model or loaded_model
        chat = day24_agent().ChatClient(api_key, model)
    loaded_retriever = retriever
    if loaded_retriever is None:
        loaded_retriever = open_retriever(strategy=index_name, mode=mode)
    loaded_session = session or ChatSession(index_name=index_name)
    return ChatAgent(
        chat,
        retriever=loaded_retriever,
        session=loaded_session,
        strategy=index_name,
        mode=mode,
        restore_fn=restore_fn,
    )
