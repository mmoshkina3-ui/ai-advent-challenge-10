"""День 23. Агент с улучшенным RAG: фильтр, лексический поиск и переформулировка.

Режимы поиска переключаются параметрами: vector, vector_filter, hybrid, rewrite, full.
Индекс — fixed или structural из дня 21, без пересборки.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import paths
from embeddings import DEFAULT_CACHE, DEFAULT_MODEL as EMBEDDING_MODEL, FastEmbedEmbedder
from store import ChunkIndex, index_path

from hits import RankedHit, slim_hits
from retrieve import RetrieveConfig, RetrieveResult, Retriever
from rewrite import build_rewrite_messages, parse_rewrite
from settings import (
    CHAT_MODEL,
    CHAT_TEMPERATURE,
    DEFAULT_INDEX,
    DEFAULT_MODE,
    TOP_K_AFTER,
)

API_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_CHAT_MODEL = CHAT_MODEL
REQUEST_TIMEOUT = 90
MAX_RETRIES = 4

SYSTEM_RAG = (
    "Ты отвечаешь на вопрос только по переданным фрагментам документов (чанкам). "
    "Опирайся на них и не выдумывай факты, которых нет в контексте. "
    "Если в чанках есть точные имена, идентификаторы, маркеры, коды ошибок, "
    "номера версий и числа, которые отвечают на вопрос, скопируй их в ответ дословно, "
    "не заменяй пересказом и не опускай. Не говори, что факта нет, если он есть "
    "хотя бы в одном фрагменте. Если в чанках нет ответа, явно скажи, что в "
    "переданном контексте этого нет. При необходимости укажи источник и секцию чанка."
)


def load_env() -> None:
    for path in (
        paths.ROOT / ".env",
        paths.DAY22 / ".env",
        paths.REPO / "day02" / ".env",
        paths.DAY21 / ".env",
    ):
        if not path.exists():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def load_settings() -> tuple[str, str]:
    load_env()
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key or api_key == "сюда_ключ":
        raise SystemExit(
            "Нет ключа. Задай DEEPSEEK_API_KEY в окружении или положи в day23/.env, day22/.env или day02/.env."
        )
    return api_key, os.environ.get("LLM_MODEL") or DEFAULT_CHAT_MODEL


def resolve_index_path(strategy: str = DEFAULT_INDEX) -> Path:
    return index_path(strategy, directory=paths.DAY21 / "indexes")


def load_index(strategy: str = DEFAULT_INDEX) -> ChunkIndex:
    location = resolve_index_path(strategy)
    if not location.is_file():
        raise FileNotFoundError(
            f"Нет индекса {location}. Сначала собери его в day21: python check_index.py"
        )
    return ChunkIndex.load(location)


def load_embedder() -> FastEmbedEmbedder:
    load_env()
    cache = Path(os.environ.get("FASTEMBED_CACHE_PATH") or paths.DAY21 / ".cache" / "fastembed" or DEFAULT_CACHE)
    model = os.environ.get("EMBEDDING_MODEL") or EMBEDDING_MODEL
    return FastEmbedEmbedder(model_name=model, cache_dir=cache)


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


def build_rag_messages(question: str, hits: list[Any]) -> list[dict[str, str]]:
    context = build_context(hits)
    user = (
        "Ниже фрагменты документов с метаданными source, title, section и chunk_id.\n\n"
        f"{context}\n\n"
        f"Вопрос: {question}\n\n"
        "Ответь по этим чанкам. Точные имена, версии, коды и числа из фрагментов "
        "скопируй дословно. Факты, которых в них нет, не добавляй."
    )
    return [
        {"role": "system", "content": SYSTEM_RAG},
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

    def __init__(self, api_key: str, model: str, temperature: float = CHAT_TEMPERATURE) -> None:
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.last_payload: dict | None = None

    def complete(self, messages: list[dict[str, str]]) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
        }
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


class RagAgent:
    """Поиск в выбранном режиме, затем ответ модели по найденным чанкам."""

    def __init__(
        self,
        chat: ChatClient,
        retriever: Retriever | None = None,
        *,
        strategy: str = DEFAULT_INDEX,
        mode: str = DEFAULT_MODE,
        k: int = TOP_K_AFTER,
    ) -> None:
        if k < 1:
            raise ValueError("k должен быть >= 1")
        self.chat = chat
        self.retriever = retriever
        self.strategy = strategy
        self.mode = mode
        self.k = k
        self.last_payload: dict | None = None
        self.last_rewrite_payload: dict | None = None

    def rewrite_query(self, question: str) -> str:
        messages = build_rewrite_messages(question)
        raw = self.chat.complete(messages)
        self.last_rewrite_payload = payload_for_print(getattr(self.chat, "last_payload", None))
        return parse_rewrite(raw, question)

    def retrieve(
        self,
        question: str,
        *,
        mode: str | None = None,
        rewritten_query: str | None = None,
    ) -> RetrieveResult:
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
        hits = result.hits
        messages = build_rag_messages(question, hits)
        answer = ""
        request_body: dict | None = None
        if not retrieve_only:
            answer = self.chat.complete(messages)
            request_body = payload_for_print(getattr(self.chat, "last_payload", None))
            self.last_payload = request_body
        return {
            "question": question,
            "search_query": result.search_query,
            "rewritten_query": result.rewritten_query,
            "mode": result.mode,
            "strategy": result.index_name or self.strategy,
            "k": len(hits),
            "k_before": result.k_before,
            "k_after": result.k_after,
            "score_threshold": result.score_threshold,
            "dropped": result.dropped,
            "hits": [hit.as_dict() if isinstance(hit, RankedHit) else hit for hit in hits],
            "messages": messages,
            "answer": answer,
            "request_body": request_body,
            "rewrite_request": self.last_rewrite_payload,
        }


def open_retriever(
    *,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: ChunkIndex | None = None,
    embedder: Any = None,
    config: RetrieveConfig | None = None,
) -> Retriever:
    loaded_index = index if index is not None else load_index(strategy)
    loaded_embedder = embedder if embedder is not None else load_embedder()
    settings = config or RetrieveConfig(mode=mode, index_name=strategy)
    return Retriever(loaded_index, loaded_embedder, config=settings)


def open_agent(
    *,
    api_key: str | None = None,
    model: str | None = None,
    strategy: str = DEFAULT_INDEX,
    mode: str = DEFAULT_MODE,
    index: ChunkIndex | None = None,
    embedder: Any = None,
    retriever: Retriever | None = None,
) -> RagAgent:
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
    return RagAgent(chat, retriever=loaded, strategy=strategy, mode=mode)


# re-export for checks and the page
__all__ = [
    "ChatClient",
    "RagAgent",
    "SYSTEM_RAG",
    "build_context",
    "build_rag_messages",
    "format_hit",
    "load_embedder",
    "load_index",
    "load_settings",
    "open_agent",
    "open_retriever",
    "payload_for_print",
    "slim_hits",
]
