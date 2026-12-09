"""Контекст из чанков: полный текст и три приёма из дней 9 и 10.

sliding: как окно дня 10, но по ранжированным чанкам, остаются верхние k.
facts: как липкие факты дня 10, только предложения, которые цепляются за вопрос.
summary: как памятка дня 9, те же дословные предложения коротким списком.
Цитата проверяется по исходному чанку, не по урезанной строке.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

import bridge
from settings import (
    AUTO_PROMPT_FRACTION,
    CHARS_PER_TOKEN_ESTIMATE,
    FACTS_MAX_CHUNKS,
    FACTS_MAX_SENTENCES,
    SLIDING_K,
    SUMMARY_MAX_CHARS,
)

_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё]{5,}")
_STOP = {
    "какой",
    "какая",
    "какие",
    "какое",
    "каким",
    "какими",
    "какую",
    "которой",
    "который",
    "которая",
    "которые",
    "котором",
    "сколько",
    "почему",
    "зачем",
    "после",
    "перед",
    "между",
    "только",
    "можно",
    "нужно",
    "будет",
    "были",
    "было",
    "есть",
    "этот",
    "этого",
    "этом",
    "этой",
    "если",
    "когда",
    "также",
    "через",
    "вопрос",
    "ответа",
    "ответ",
}


@dataclass
class ContextPack:
    strategy: str
    text: str
    hits: list[dict[str, Any]]
    chunk_ids: list[str]
    char_count: int
    sentence_count: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "char_count": self.char_count,
            "chunk_ids": list(self.chunk_ids),
            "sentence_count": self.sentence_count,
            "chunks_in_prompt": len(self.chunk_ids),
        }


def hit_dict(hit: Any) -> dict[str, Any]:
    if isinstance(hit, dict):
        data = dict(hit)
    elif hasattr(hit, "as_dict"):
        data = hit.as_dict()
    else:
        data = {
            "chunk_id": getattr(hit, "chunk_id", ""),
            "source": getattr(hit, "source", ""),
            "title": getattr(hit, "title", ""),
            "section": getattr(hit, "section", ""),
            "text": getattr(hit, "text", ""),
            "score": getattr(hit, "score", None),
        }
    if not data.get("text"):
        data["text"] = data.get("preview") or ""
    return data


def copy_hits(hits: list[Any]) -> list[dict[str, Any]]:
    return [hit_dict(hit) for hit in hits]


def split_pieces(text: str) -> list[str]:
    """Куски по границе предложения или строки. Кусок остаётся подстрокой исходного текста."""
    pieces: list[str] = []
    buf: list[str] = []
    for char in text or "":
        buf.append(char)
        if char in ".!?\n":
            piece = "".join(buf).strip()
            buf = []
            if len(piece) >= 2:
                pieces.append(piece)
    tail = "".join(buf).strip()
    if len(tail) >= 2:
        pieces.append(tail)
    return pieces


def content_words(question: str) -> list[str]:
    words: list[str] = []
    seen: set[str] = set()
    for raw in _WORD_RE.findall(question or ""):
        word = raw.lower()
        if word in _STOP or word in seen:
            continue
        seen.add(word)
        words.append(word)
    return words


def useful_identifiers(question: str) -> list[str]:
    lexical = bridge.load_lexical()
    found: list[str] = []
    seen: set[str] = set()
    for token in lexical.identifier_tokens(question or ""):
        if token in seen:
            continue
        if len(token) >= 4 or any(char in token for char in "_-."):
            seen.add(token)
            found.append(token)
    return found


def piece_matches(piece: str, identifiers: list[str], words: list[str]) -> bool:
    folded = piece.lower()
    for token in identifiers:
        if token.lower() in folded:
            return True
    hits = sum(1 for word in words if word in folded)
    need = 1 if len(words) <= 3 else 2
    return hits >= need


def _header(hit: dict[str, Any], index: int) -> str:
    return (
        f"[{index}] chunk_id={hit.get('chunk_id') or ''} "
        f"source={hit.get('source') or ''} "
        f"title={hit.get('title') or ''} "
        f"section={hit.get('section') or ''}"
    )


def _render_blocks(blocks: list[tuple[dict[str, Any], str]]) -> str:
    if not blocks:
        return "(чанков нет)"
    parts = []
    for index, (hit, body) in enumerate(blocks, start=1):
        parts.append(f"{_header(hit, index)}\n{body}".rstrip())
    return "\n\n".join(parts)


def pack_full(hits: list[Any]) -> ContextPack:
    rows = copy_hits(hits)
    blocks = [(hit, str(hit.get("text") or "")) for hit in rows]
    text = _render_blocks(blocks)
    return ContextPack(
        strategy="full",
        text=text,
        hits=rows,
        chunk_ids=[str(hit.get("chunk_id") or "") for hit in rows],
        char_count=len(text),
        sentence_count=sum(len(split_pieces(str(hit.get("text") or ""))) for hit in rows),
    )


def pack_sliding(hits: list[Any], k: int = SLIDING_K) -> ContextPack:
    rows = copy_hits(hits)[: max(0, k)]
    packed = pack_full(rows)
    return ContextPack(
        strategy="sliding",
        text=packed.text,
        hits=copy_hits(hits),
        chunk_ids=packed.chunk_ids,
        char_count=packed.char_count,
        sentence_count=packed.sentence_count,
    )


def select_sentences(
    hits: list[Any],
    question: str,
    *,
    max_chunks: int = FACTS_MAX_CHUNKS,
    max_sentences: int = FACTS_MAX_SENTENCES,
) -> list[tuple[dict[str, Any], list[str]]]:
    """Предложения по вопросу, в порядке выдачи поиска. Исходный текст чанка не меняется."""
    identifiers = useful_identifiers(question)
    words = content_words(question)
    chosen: list[tuple[dict[str, Any], list[str]]] = []
    for hit in copy_hits(hits):
        if len(chosen) >= max_chunks:
            break
        matched = [
            piece
            for piece in split_pieces(str(hit.get("text") or ""))
            if piece_matches(piece, identifiers, words)
        ]
        if not matched:
            continue
        chosen.append((hit, matched[:max_sentences]))
    if not chosen and hits:
        first = copy_hits(hits[:1])[0]
        pieces = split_pieces(str(first.get("text") or ""))[:1]
        if pieces:
            chosen.append((first, pieces))
    return chosen


def pack_facts(hits: list[Any], question: str) -> ContextPack:
    selected = select_sentences(hits, question)
    blocks = [(hit, "\n".join(pieces)) for hit, pieces in selected]
    text = _render_blocks(blocks)
    return ContextPack(
        strategy="facts",
        text=text,
        hits=copy_hits(hits),
        chunk_ids=[str(hit.get("chunk_id") or "") for hit, _pieces in selected],
        char_count=len(text),
        sentence_count=sum(len(pieces) for _hit, pieces in selected),
    )


def pack_summary(hits: list[Any], question: str, *, max_chars: int = SUMMARY_MAX_CHARS) -> ContextPack:
    """Памятка дня 9: короче полного чанка, каждая строка дословно из чанка."""
    selected = select_sentences(hits, question)
    lines = [
        "Памятка по найденным фрагментам. Каждая строка с текстом - дословное предложение из чанка, не пересказ."
    ]
    used: list[tuple[dict[str, Any], list[str]]] = []
    for hit, pieces in selected:
        header = (
            f"- chunk_id={hit.get('chunk_id') or ''} "
            f"source={hit.get('source') or ''} "
            f"section={hit.get('section') or ''}"
        )
        kept: list[str] = []
        for piece in pieces:
            candidate = "\n".join(lines + [header] + [f"  {item}" for item in kept + [piece]])
            if len(candidate) > max_chars and kept:
                break
            if len(candidate) > max_chars and not kept and len(lines) > 1:
                break
            kept.append(piece)
        if not kept:
            continue
        lines.append(header)
        for piece in kept:
            lines.append(f"  {piece}")
        used.append((hit, kept))
    text = "\n".join(lines)
    return ContextPack(
        strategy="summary",
        text=text,
        hits=copy_hits(hits),
        chunk_ids=[str(hit.get("chunk_id") or "") for hit, _pieces in used],
        char_count=len(text),
        sentence_count=sum(len(pieces) for _hit, pieces in used),
    )


def estimate_tokens(text: str) -> int:
    return max(1, len(text or "") // CHARS_PER_TOKEN_ESTIMATE)


def pack_auto(hits: list[Any], question: str, num_ctx: int) -> ContextPack:
    """Самый широкий вариант, который по грубой оценке помещается в долю окна."""
    budget = max(128, int(num_ctx * AUTO_PROMPT_FRACTION))
    full = pack_full(hits)
    if estimate_tokens(full.text) <= budget:
        return full
    facts = pack_facts(hits, question)
    if estimate_tokens(facts.text) <= budget:
        return facts
    summary = pack_summary(hits, question)
    if estimate_tokens(summary.text) <= budget:
        return summary
    return pack_sliding(hits, k=1)


def pack_context(
    hits: list[Any],
    question: str,
    strategy: str,
    *,
    num_ctx: int = 4096,
) -> ContextPack:
    if strategy == "full":
        return pack_full(hits)
    if strategy == "sliding":
        return pack_sliding(hits)
    if strategy == "facts":
        return pack_facts(hits, question)
    if strategy == "summary":
        return pack_summary(hits, question)
    if strategy == "auto":
        return pack_auto(hits, question, num_ctx)
    raise ValueError(f"Неизвестная стратегия контекста: {strategy}")


def keep_verbatim_spans(raw_spans: list[str], hits: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Оставляет только те строки модели, которые дословно есть в исходном чанке."""
    cite = bridge.load_core()["cite"]
    kept: list[dict[str, str]] = []
    for span in raw_spans:
        text = (span or "").strip()
        if len(text) < 2:
            continue
        for hit in hits:
            chunk_text = str(hit.get("text") or "")
            if cite.quote_in_text(text, chunk_text):
                kept.append(
                    {
                        "text": text,
                        "chunk_id": str(hit.get("chunk_id") or ""),
                        "source": str(hit.get("source") or ""),
                    }
                )
                break
    return kept


def compress_with_model(
    hits: list[Any],
    question: str,
    complete: Callable[[list[dict[str, str]]], str],
) -> ContextPack:
    """Сжатие моделью. В локальном режиме complete должен быть вызовом Ollama.

    В промпт попадают только проверенные дословные куски. Пересказ отбрасывается.
    """
    rows = copy_hits(hits)
    shown = pack_full(rows).text
    messages = [
        {
            "role": "user",
            "content": (
                "Выпиши JSON {\"sentences\": [\"...\"]}. "
                "Каждый элемент - дословное предложение из фрагментов, которое помогает ответить на вопрос. "
                "Не пересказывай.\n\n"
                f"{shown}\n\nВопрос: {question}"
            ),
        }
    ]
    raw = complete(messages)
    data = bridge.load_core()["parse"].extract_json_object(raw or "") or {}
    spans = data.get("sentences") if isinstance(data, dict) else None
    if not isinstance(spans, list):
        spans = []
    verified = keep_verbatim_spans([str(item) for item in spans], rows)
    lines = [
        "Памятка, сжатая локальной моделью. Каждая строка проверена: она дословно есть в исходном чанке."
    ]
    chunk_ids: list[str] = []
    for item in verified:
        if item["chunk_id"] not in chunk_ids:
            chunk_ids.append(item["chunk_id"])
        lines.append(
            f"- chunk_id={item['chunk_id']} source={item['source']}\n  {item['text']}"
        )
    if len(lines) == 1:
        # Модель не дала ни одной проверяемой строки: детерминированная памятка.
        fallback = pack_summary(rows, question)
        return ContextPack(
            strategy="summary-model",
            text=fallback.text,
            hits=rows,
            chunk_ids=fallback.chunk_ids,
            char_count=fallback.char_count,
            sentence_count=fallback.sentence_count,
        )
    text = "\n".join(lines)
    return ContextPack(
        strategy="summary-model",
        text=text,
        hits=rows,
        chunk_ids=chunk_ids,
        char_count=len(text),
        sentence_count=len(verified),
    )
