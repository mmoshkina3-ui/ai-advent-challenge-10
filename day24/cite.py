"""Дословная сверка цитат с текстом исходного чанка.

Нормализация только пробелов и кавычек. Перефразирование и «почти дословно»
считаются несовпадением.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Sequence

from parse import Quote


QUOTE_MAP = {
    "«": '"',
    "»": '"',
    "“": '"',
    "”": '"',
    "„": '"',
    "‟": '"',
    "‹": "'",
    "›": "'",
    "‘": "'",
    "’": "'",
    "‚": "'",
    "‛": "'",
    "`": "'",
    "´": "'",
}


def normalize_cite(text: str) -> str:
    value = text or ""
    for src, dst in QUOTE_MAP.items():
        value = value.replace(src, dst)
    value = value.replace("\u00a0", " ").replace("\u202f", " ").replace("\ufeff", "")
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def quote_in_text(quote: str, chunk_text: str) -> bool:
    pin = normalize_cite(quote)
    if not pin:
        return False
    return pin in normalize_cite(chunk_text)


def _field(hit: Any, name: str, default: str = "") -> str:
    if isinstance(hit, dict):
        value = hit.get(name, default)
    else:
        value = getattr(hit, name, default)
    return default if value is None else str(value)


def hit_text(hit: Any) -> str:
    return _field(hit, "text") or _field(hit, "preview")


def hit_chunk_id(hit: Any) -> str:
    return _field(hit, "chunk_id")


def hit_source(hit: Any) -> str:
    return _field(hit, "source") or _field(hit, "file")


def find_chunk(hits: Sequence[Any], quote: Quote) -> Any | None:
    if quote.chunk_id:
        for hit in hits:
            if hit_chunk_id(hit) == quote.chunk_id:
                return hit
        return None
    if quote.source:
        for hit in hits:
            source = hit_source(hit)
            if source == quote.source or source.endswith("/" + quote.source) or quote.source.endswith("/" + source):
                if quote_in_text(quote.text, hit_text(hit)):
                    return hit
        return None
    for hit in hits:
        if quote_in_text(quote.text, hit_text(hit)):
            return hit
    return None


@dataclass(frozen=True)
class QuoteCheck:
    quote: Quote
    found: bool
    chunk_id: str
    source: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "text": self.quote.text,
            "chunk_id": self.quote.chunk_id or self.chunk_id,
            "source": self.quote.source or self.source,
            "found": self.found,
        }


def check_quote(quote: Quote, hits: Sequence[Any]) -> QuoteCheck:
    hit = find_chunk(hits, quote)
    if hit is None:
        return QuoteCheck(quote=quote, found=False, chunk_id=quote.chunk_id, source=quote.source)
    text = hit_text(hit)
    return QuoteCheck(
        quote=quote,
        found=quote_in_text(quote.text, text),
        chunk_id=hit_chunk_id(hit),
        source=hit_source(hit),
    )


def check_quotes(quotes: Sequence[Quote], hits: Sequence[Any]) -> list[QuoteCheck]:
    return [check_quote(quote, hits) for quote in quotes]


def unconfirmed_count(checks: Sequence[QuoteCheck]) -> int:
    return sum(1 for item in checks if not item.found)
