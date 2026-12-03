"""Разбор ответа модели: JSON или текстовые секции answer / sources / quotes."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Source:
    source: str
    section: str = ""
    chunk_id: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"source": self.source, "section": self.section, "chunk_id": self.chunk_id}

    def is_empty(self) -> bool:
        return not (self.source or self.section or self.chunk_id)


@dataclass(frozen=True)
class Quote:
    text: str
    chunk_id: str = ""
    source: str = ""

    def as_dict(self) -> dict[str, str]:
        return {"text": self.text, "chunk_id": self.chunk_id, "source": self.source}

    def is_empty(self) -> bool:
        return not self.text.strip()


@dataclass(frozen=True)
class ParsedAnswer:
    answer: str
    sources: tuple[Source, ...] = field(default_factory=tuple)
    quotes: tuple[Quote, ...] = field(default_factory=tuple)
    raw: str = ""
    format: str = "empty"

    def as_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "sources": [item.as_dict() for item in self.sources],
            "quotes": [item.as_dict() for item in self.quotes],
            "format": self.format,
        }


def strip_fence(text: str) -> str:
    value = (text or "").strip()
    if not value.startswith("```"):
        return value
    lines = value.splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


def extract_json_object(text: str) -> dict[str, Any] | None:
    value = strip_fence(text)
    if not value:
        return None
    candidates = [value]
    start = value.find("{")
    end = value.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidates.append(value[start : end + 1])
    for item in candidates:
        try:
            data = json.loads(item)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            return data
    return None


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _parse_source(item: Any) -> Source | None:
    if isinstance(item, str):
        text = item.strip()
        if not text:
            return None
        return Source(source=text)
    if not isinstance(item, dict):
        return None
    source = Source(
        source=_as_text(item.get("source") or item.get("file") or item.get("path")),
        section=_as_text(item.get("section") or item.get("title")),
        chunk_id=_as_text(item.get("chunk_id") or item.get("id")),
    )
    return None if source.is_empty() else source


def _parse_quote(item: Any) -> Quote | None:
    if isinstance(item, str):
        text = item.strip()
        if not text:
            return None
        return Quote(text=text)
    if not isinstance(item, dict):
        return None
    text = _as_text(item.get("text") or item.get("quote") or item.get("fragment"))
    if not text:
        return None
    return Quote(
        text=text,
        chunk_id=_as_text(item.get("chunk_id") or item.get("id")),
        source=_as_text(item.get("source") or item.get("file")),
    )


def from_mapping(data: dict[str, Any], raw: str, fmt: str) -> ParsedAnswer:
    answer = _as_text(data.get("answer") or data.get("text") or data.get("response"))
    sources = tuple(
        item
        for item in (_parse_source(row) for row in (data.get("sources") or data.get("source") or []))
        if item is not None
    )
    quotes = tuple(
        item
        for item in (_parse_quote(row) for row in (data.get("quotes") or data.get("citations") or []))
        if item is not None
    )
    return ParsedAnswer(answer=answer, sources=sources, quotes=quotes, raw=raw, format=fmt)


_SECTION_RE = re.compile(
    r"^(?:#{1,3}\s*)?(ответ|answer|источники|sources|цитаты|quotes|citations)\s*[:：]?\s*$",
    re.IGNORECASE,
)


def _section_blocks(text: str) -> dict[str, str]:
    blocks: dict[str, list[str]] = {}
    current = "answer"
    blocks[current] = []
    for raw_line in (text or "").splitlines():
        line = raw_line.strip()
        match = _SECTION_RE.match(line)
        if match:
            label = match.group(1).lower()
            if label in {"ответ", "answer"}:
                current = "answer"
            elif label in {"источники", "sources"}:
                current = "sources"
            else:
                current = "quotes"
            blocks.setdefault(current, [])
            continue
        blocks.setdefault(current, []).append(raw_line)
    return {key: "\n".join(lines).strip() for key, lines in blocks.items()}


def _split_items(block: str) -> list[str]:
    items: list[str] = []
    for raw in re.split(r"\n+", block or ""):
        line = raw.strip()
        if not line:
            continue
        line = re.sub(r"^[-*•]\s*", "", line)
        line = re.sub(r"^\d+[.)]\s*", "", line)
        if line:
            items.append(line)
    return items


def _source_from_line(line: str) -> Source | None:
    chunk_id = ""
    section = ""
    source = line
    match = re.search(r"chunk_id\s*=\s*([^\s,;]+)", line, re.IGNORECASE)
    if match:
        chunk_id = match.group(1).strip().strip("\"'")
        source = (line[: match.start()] + line[match.end() :]).strip(" ,;")
    match = re.search(r"section\s*=\s*(.+?)(?=\s+(?:source|chunk_id)\s*=|$)", line, re.IGNORECASE)
    if match:
        section = match.group(1).strip().strip("\"'")
    match = re.search(r"source\s*=\s*([^\s,;]+)", line, re.IGNORECASE)
    if match:
        source = match.group(1).strip().strip("\"'")
    if not (source or section or chunk_id):
        return None
    return Source(source=source, section=section, chunk_id=chunk_id)


def _quote_from_line(line: str) -> Quote | None:
    text = line.strip()
    chunk_id = ""
    source = ""
    meta = re.search(r"\(([^()]*(?:chunk_id|source)[^()]*)\)\s*$", text, re.IGNORECASE)
    if meta:
        info = meta.group(1)
        text = text[: meta.start()].strip()
        cid = re.search(r"chunk_id\s*=\s*([^\s,;]+)", info, re.IGNORECASE)
        if cid:
            chunk_id = cid.group(1).strip().strip("\"'")
        src = re.search(r"source\s*=\s*([^\s,;]+)", info, re.IGNORECASE)
        if src:
            source = src.group(1).strip().strip("\"'")
    text = text.strip(" «»\"'")
    if not text:
        return None
    return Quote(text=text, chunk_id=chunk_id, source=source)


def from_sections(raw: str) -> ParsedAnswer:
    blocks = _section_blocks(strip_fence(raw))
    sources = tuple(
        item
        for item in (_source_from_line(line) for line in _split_items(blocks.get("sources") or ""))
        if item is not None
    )
    quotes = tuple(
        item
        for item in (_quote_from_line(line) for line in _split_items(blocks.get("quotes") or ""))
        if item is not None
    )
    return ParsedAnswer(
        answer=(blocks.get("answer") or "").strip(),
        sources=sources,
        quotes=quotes,
        raw=raw,
        format="sections",
    )


def parse_response(raw: str) -> ParsedAnswer:
    data = extract_json_object(raw or "")
    if data is not None:
        return from_mapping(data, raw or "", "json")
    if (raw or "").strip():
        return from_sections(raw)
    return ParsedAnswer(answer="", raw=raw or "", format="empty")
