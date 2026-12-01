"""Детерминированная оценка разрывов и потери контекста у чанков."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, asdict

from chunking import Chunk, Span, heading_spans, line_spans, python_definition_spans
from documents import Document

TERMINAL = set(".!?…")
CLOSING = set("»\"')”’]")
TABLE_RE = re.compile(r"^\s*\|.+\|\s*$")
LIST_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+\S")
HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
FENCE_RE = re.compile(r"^```")


@dataclass(frozen=True)
class ChunkFlags:
    chunk_id: str
    breaks_sentence: bool
    breaks_function: bool
    breaks_table: bool
    breaks_list: bool
    orphan_heading: bool
    missing_heading: bool
    code_without_signature: bool

    @property
    def any_break(self) -> bool:
        return self.breaks_sentence or self.breaks_function or self.breaks_table or self.breaks_list

    @property
    def lost_context(self) -> bool:
        return self.orphan_heading or self.missing_heading or self.code_without_signature


@dataclass(frozen=True)
class StructureMap:
    headings: tuple[Span, ...]
    sections: tuple[Span, ...]
    functions: tuple[Span, ...]
    signatures: tuple[Span, ...]
    tables: tuple[Span, ...]
    lists: tuple[Span, ...]


def _line_text(raw: str) -> str:
    return raw.rstrip("\n")


def block_spans(text: str, predicate) -> tuple[Span, ...]:
    spans: list[Span] = []
    block_start: int | None = None
    block_end = 0
    for start, end, raw in line_spans(text):
        if predicate(_line_text(raw)):
            if block_start is None:
                block_start = start
            block_end = end
            continue
        if block_start is not None:
            # A single blank line inside a list/table does not close the block.
            if not _line_text(raw).strip() and _next_line_matches(text, end, predicate):
                block_end = end
                continue
            spans.append(Span(start=block_start, end=block_end))
            block_start = None
    if block_start is not None:
        spans.append(Span(start=block_start, end=block_end))
    return tuple(spans)


def _next_line_matches(text: str, pos: int, predicate) -> bool:
    for start, end, raw in line_spans(text):
        if start >= pos:
            body = _line_text(raw)
            if not body.strip():
                continue
            return bool(predicate(body))
    return False


def is_table_line(line: str) -> bool:
    return bool(TABLE_RE.match(line))


def is_list_line(line: str) -> bool:
    return bool(LIST_RE.match(line))


def _function_like_spans(text: str) -> tuple[tuple[Span, ...], tuple[Span, ...]]:
    parsed = python_definition_spans(text)
    if parsed:
        signatures = tuple(_signature_span(text, span) for span in parsed)
        return tuple(parsed), signatures
    return _indented_definitions(text)


def _signature_span(text: str, function: Span) -> Span:
    newline = text.find("\n", function.start)
    end = newline + 1 if newline != -1 and newline < function.end else function.end
    # If the signature is wrapped, include lines until a line ending with ':' (def/class header).
    probe = function.start
    while probe < function.end:
        line_end = text.find("\n", probe)
        if line_end == -1 or line_end >= function.end:
            end = function.end
            break
        line = text[probe:line_end]
        end = line_end + 1
        if line.rstrip().endswith(":"):
            break
        probe = line_end + 1
    return Span(start=function.start, end=end, name=function.name)


def _indented_definitions(text: str) -> tuple[tuple[Span, ...], tuple[Span, ...]]:
    header = re.compile(r"^(\s*)(def|async def|class)\s+\S+")
    functions: list[Span] = []
    signatures: list[Span] = []
    current: tuple[int, int, int, str] | None = None  # start, indent, sig_end, name
    for start, end, raw in line_spans(text):
        line = _line_text(raw)
        if FENCE_RE.match(line.strip()):
            if current is not None:
                functions.append(Span(start=current[0], end=start, name=current[3]))
                current = None
            continue
        match = header.match(line)
        if match:
            indent = len(match.group(1).replace("\t", "    "))
            name = line[match.end(2):].strip().split("(")[0].split(":")[0].strip()
            if current is not None and indent <= current[1]:
                functions.append(Span(start=current[0], end=start, name=current[3]))
                signatures.append(Span(start=current[0], end=current[2], name=current[3]))
            current = (start, indent, end, name)
            continue
        if current is not None:
            stripped = line.strip()
            if not stripped:
                continue
            indent = len(line[: len(line) - len(line.lstrip())].replace("\t", "    "))
            if indent <= current[1] and stripped and not stripped.startswith("#"):
                functions.append(Span(start=current[0], end=start, name=current[3]))
                signatures.append(Span(start=current[0], end=current[2], name=current[3]))
                current = None
    if current is not None:
        functions.append(Span(start=current[0], end=len(text), name=current[3]))
        signatures.append(Span(start=current[0], end=current[2], name=current[3]))
    return tuple(functions), tuple(signatures)


def _section_spans(text: str) -> tuple[Span, ...]:
    headings = heading_spans(text)
    if not headings:
        return ()
    sections: list[Span] = []
    for index, heading in enumerate(headings):
        end = headings[index + 1].start if index + 1 < len(headings) else len(text)
        sections.append(Span(start=heading.start, end=end, name=heading.name, level=heading.level))
    return tuple(sections)


def build_structure(document: Document) -> StructureMap:
    functions, signatures = _function_like_spans(document.text)
    return StructureMap(
        headings=tuple(heading_spans(document.text)),
        sections=_section_spans(document.text),
        functions=functions,
        signatures=signatures,
        tables=block_spans(document.text, is_table_line),
        lists=block_spans(document.text, is_list_line),
    )


def _inside(span: Span, pos: int) -> bool:
    return span.start < pos < span.end


def _overlaps(span: Span, start: int, end: int) -> bool:
    return start < span.end and end > span.start


def _contains(span: Span, start: int, end: int) -> bool:
    return start <= span.start and end >= span.end


def at_sentence_boundary(text: str, pos: int) -> bool:
    if pos <= 0 or pos >= len(text):
        return True
    if _is_block_cut(text, pos):
        return True
    index = pos - 1
    while index >= 0 and text[index] in " \t":
        index -= 1
    if index < 0:
        return True
    while index >= 0 and text[index] in CLOSING:
        index -= 1
    if index < 0:
        return True
    if text[index] in TERMINAL:
        return True
    if text[index] == "\n":
        return _is_block_cut(text, pos)
    return False


def _line_at(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end == -1:
        end = len(text)
    return text[start:end]


def _previous_line(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos)
    if start <= 0:
        return ""
    prev_start = text.rfind("\n", 0, start) + 1
    return text[prev_start:start]


def _is_block_cut(text: str, pos: int) -> bool:
    if pos <= 0 or pos >= len(text):
        return True
    # Paragraph break: cut sits on a blank line or right after one.
    left = text[:pos]
    right = text[pos:]
    if left.endswith("\n\n") or right.startswith("\n") and left.endswith("\n"):
        return True
    current = _line_at(text, pos if pos < len(text) else pos - 1).strip()
    previous = _previous_line(text, pos).strip()
    # Cut at the beginning of a new line that starts a block.
    at_bol = pos == 0 or text[pos - 1] == "\n"
    if at_bol and (
        HEADING_RE.match(current)
        or TABLE_RE.match(current)
        or LIST_RE.match(current)
        or FENCE_RE.match(current)
        or not current
    ):
        return True
    if HEADING_RE.match(previous) and at_bol:
        return True
    return False



def at_definition_boundary(pos: int, structure: StructureMap) -> bool:
    return any(span.start == pos or span.end == pos for span in structure.functions)


def _innermost(spans: tuple[Span, ...], pos: int) -> list[Span]:
    covering = [span for span in spans if span.start < pos < span.end]
    if not covering:
        return []
    smallest = min(span.end - span.start for span in covering)
    return [span for span in covering if span.end - span.start == smallest]


def cut_breaks_function(pos: int, functions: tuple[Span, ...]) -> bool:
    covering = [span for span in functions if span.start < pos < span.end]
    if not covering:
        return False
    if any(span.start == pos or span.end == pos for span in functions):
        return False
    inner = min(covering, key=lambda span: span.end - span.start)
    children = [
        span
        for span in functions
        if span.start >= inner.start and span.end <= inner.end and span is not inner
    ]
    if children and not any(child.start < pos < child.end for child in children):
        # Разрыв между методами класса не считаем разрывом тела функции.
        return False
    return True


def analyze_chunk(chunk: Chunk, document: Document, structure: StructureMap | None = None) -> ChunkFlags:
    structure = structure or build_structure(document)
    text = document.text
    start, end = chunk.start, chunk.end
    breaks_sentence = (
        not at_sentence_boundary(text, start) and not at_definition_boundary(start, structure)
    ) or (
        not at_sentence_boundary(text, end) and not at_definition_boundary(end, structure)
    )
    breaks_function = cut_breaks_function(start, structure.functions) or cut_breaks_function(
        end, structure.functions
    )
    breaks_table = any(_inside(span, start) or _inside(span, end) for span in structure.tables)
    breaks_list = any(_inside(span, start) or _inside(span, end) for span in structure.lists)
    orphan = _orphan_heading(chunk, structure)
    missing = _missing_heading(chunk, structure)
    unsigned = _code_without_signature(chunk, structure)
    return ChunkFlags(
        chunk_id=chunk.chunk_id,
        breaks_sentence=breaks_sentence,
        breaks_function=breaks_function,
        breaks_table=breaks_table,
        breaks_list=breaks_list,
        orphan_heading=orphan,
        missing_heading=missing,
        code_without_signature=unsigned,
    )


def _orphan_heading(chunk: Chunk, structure: StructureMap) -> bool:
    # A heading is in the chunk, but the body of that section continues after the chunk.
    for section in structure.sections:
        heading = next((item for item in structure.headings if item.start == section.start), None)
        if heading is None:
            continue
        if not _overlaps(heading, chunk.start, chunk.end):
            continue
        body_start = heading.end
        if body_start >= section.end:
            continue
        # There is body text after the heading, but this chunk ends before that body begins
        # or includes only a short prefix and drops the rest? Count when the chunk does not
        # contain any of the body (heading torn off).
        if chunk.end <= body_start and section.end > body_start:
            return True
        # Heading at the end of the chunk, body starts at/after end.
        if heading.start < chunk.end <= heading.end and section.end > heading.end:
            return True
    return False


def _missing_heading(chunk: Chunk, structure: StructureMap) -> bool:
    for section in structure.sections:
        heading = next((item for item in structure.headings if item.start == section.start), None)
        if heading is None:
            continue
        if not _overlaps(section, chunk.start, chunk.end):
            continue
        body_start = heading.end
        if chunk.start >= body_start and chunk.start < section.end:
            if not _contains(heading, chunk.start, chunk.end) and not _overlaps(heading, chunk.start, chunk.end):
                return True
    return False


def _code_without_signature(chunk: Chunk, structure: StructureMap) -> bool:
    paired = list(zip(structure.functions, structure.signatures))
    overlapping = [
        (function, signature)
        for function, signature in paired
        if _overlaps(function, chunk.start, chunk.end)
    ]
    for function, signature in overlapping:
        children = [
            inner
            for inner, _ in overlapping
            if inner.start >= function.start and inner.end <= function.end and inner is not function
        ]
        if children and any(_overlaps(child, chunk.start, chunk.end) for child in children):
            continue
        if _overlaps(signature, chunk.start, chunk.end) or _contains(signature, chunk.start, chunk.end):
            continue
        return True
    return False


def size_stats(chunks: list[Chunk]) -> dict:
    lengths = [item.char_length for item in chunks]
    if not lengths:
        return {
            "count": 0,
            "min": 0,
            "max": 0,
            "mean": 0.0,
            "median": 0.0,
            "total_chars": 0,
        }
    return {
        "count": len(lengths),
        "min": min(lengths),
        "max": max(lengths),
        "mean": round(statistics.mean(lengths), 1),
        "median": round(statistics.median(lengths), 1),
        "total_chars": sum(lengths),
    }


def summarize_flags(chunks: list[Chunk], flags: list[ChunkFlags]) -> dict:
    def count(attr: str) -> int:
        return sum(1 for item in flags if getattr(item, attr))

    return {
        "sizes": size_stats(chunks),
        "breaks": {
            "sentence": count("breaks_sentence"),
            "function": count("breaks_function"),
            "table": count("breaks_table"),
            "list": count("breaks_list"),
            "any": sum(1 for item in flags if item.any_break),
        },
        "lost_context": {
            "orphan_heading": count("orphan_heading"),
            "missing_heading": count("missing_heading"),
            "code_without_signature": count("code_without_signature"),
            "any": sum(1 for item in flags if item.lost_context),
        },
    }


def compare_strategies(
    documents: list[Document],
    by_strategy: dict[str, list[Chunk]],
) -> dict:
    structures = {item.source: build_structure(item) for item in documents}
    docs = {item.source: item for item in documents}
    result: dict[str, dict] = {}
    details: dict[str, list[dict]] = {}
    for name, chunks in by_strategy.items():
        flags: list[ChunkFlags] = []
        rows: list[dict] = []
        for chunk in chunks:
            document = docs[chunk.source]
            item = analyze_chunk(chunk, document, structures[chunk.source])
            flags.append(item)
            rows.append(asdict(item))
        result[name] = summarize_flags(chunks, flags)
        details[name] = rows
    return {"strategies": result, "flags": details}
