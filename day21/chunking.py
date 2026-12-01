"""Две стратегии нарезки: фиксированный размер и по структуре документа."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from typing import Iterable

from documents import Document

FIXED_SIZE = 500
FIXED_OVERLAP = 100
SNAP_WINDOW = 40
STRUCTURAL_MAX = 900
CODE_MAX = 8000

STRATEGY_FIXED = "fixed"
STRATEGY_STRUCTURAL = "structural"

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
LIST_RE = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+\S")
TABLE_RE = re.compile(r"^\s*\|.+\|\s*$")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source: str
    title: str
    file: str
    section: str
    strategy: str
    start: int
    end: int
    text: str
    kind: str

    @property
    def char_length(self) -> int:
        return len(self.text)

    def metadata(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "source": self.source,
            "title": self.title,
            "file": self.file,
            "section": self.section,
            "strategy": self.strategy,
            "start": self.start,
            "end": self.end,
            "char_length": self.char_length,
            "kind": self.kind,
        }


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    name: str = ""
    level: int = 0


def line_spans(text: str) -> list[tuple[int, int, str]]:
    lines: list[tuple[int, int, str]] = []
    start = 0
    for raw in text.splitlines(keepends=True):
        lines.append((start, start + len(raw), raw))
        start += len(raw)
    if not lines and text:
        lines.append((0, len(text), text))
    return lines


def offset_at(text: str, lineno: int, col: int) -> int:
    if lineno < 1:
        return 0
    current = 1
    pos = 0
    for raw in text.splitlines(keepends=True):
        if current == lineno:
            return min(pos + max(col, 0), pos + len(raw))
        pos += len(raw)
        current += 1
    return len(text)


def heading_spans(text: str) -> list[Span]:
    found: list[Span] = []
    for start, end, raw in line_spans(text):
        match = HEADING_RE.match(raw.rstrip("\n"))
        if not match:
            continue
        found.append(Span(start=start, end=end, name=match.group(2).strip(), level=len(match.group(1))))
    return found


def section_name_at(text: str, pos: int, fallback: str = "начало") -> str:
    path: list[str] = []
    levels: list[int] = []
    for span in heading_spans(text):
        if span.start > pos:
            break
        while levels and levels[-1] >= span.level:
            levels.pop()
            path.pop()
        levels.append(span.level)
        path.append(span.name)
    return " / ".join(path) if path else fallback


def _is_whitespace(char: str) -> bool:
    return char.isspace()


def snap_end(text: str, start: int, target: int, window: int = SNAP_WINDOW) -> int:
    end = min(max(target, start + 1), len(text))
    if end >= len(text):
        return len(text)
    if _is_whitespace(text[end - 1]) or _is_whitespace(text[end]):
        while end < len(text) and _is_whitespace(text[end]):
            # keep the cut before the next word; trailing spaces stay in this chunk
            break
        return end
    probe = end
    lowest = max(start + 1, end - window)
    while probe > lowest and not _is_whitespace(text[probe - 1]):
        probe -= 1
    if probe > lowest or (probe > start and _is_whitespace(text[probe - 1])):
        return probe
    return end


def snap_start(text: str, target: int, limit: int) -> int:
    start = min(max(target, 0), limit)
    if start <= 0 or start >= limit:
        return start
    if start < len(text) and not _is_whitespace(text[start]) and _is_whitespace(text[start - 1]):
        return start
    probe = start
    highest = min(limit, start + SNAP_WINDOW)
    while probe < highest and probe < len(text) and not _is_whitespace(text[probe]):
        probe += 1
    if probe < highest and probe < len(text) and _is_whitespace(text[probe]):
        while probe < limit and probe < len(text) and _is_whitespace(text[probe]):
            probe += 1
        return probe
    return start


def iter_fixed_windows(text: str, size: int = FIXED_SIZE, overlap: int = FIXED_OVERLAP) -> Iterable[tuple[int, int]]:
    if not text:
        return
    if size < 1:
        raise ValueError("size должен быть >= 1")
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap должен быть в диапазоне [0, size)")
    start = 0
    length = len(text)
    while start < length:
        end = snap_end(text, start, min(start + size, length))
        if end <= start:
            end = min(start + size, length)
        yield start, end
        if end >= length:
            return
        next_start = snap_start(text, end - overlap, end)
        if next_start <= start:
            next_start = end
        start = next_start


def python_definition_spans(text: str) -> list[Span]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    spans: list[Span] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            spans.append(_def_span(text, node, node.name))
        elif isinstance(node, ast.ClassDef):
            class_span = _def_span(text, node, node.name)
            methods = [
                _def_span(text, child, f"{node.name}.{child.name}")
                for child in node.body
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            ]
            if methods:
                spans.append(class_span)
                spans.extend(methods)
            else:
                spans.append(class_span)
    return spans


def _def_span(text: str, node: ast.AST, name: str) -> Span:
    lineno = int(getattr(node, "lineno", 1))
    col = int(getattr(node, "col_offset", 0))
    end_lineno = int(getattr(node, "end_lineno", lineno))
    end_col = int(getattr(node, "end_col_offset", 0))
    # Include decorators in the definition span.
    deco = getattr(node, "decorator_list", None) or []
    if deco:
        first = deco[0]
        lineno = int(getattr(first, "lineno", lineno))
        col = int(getattr(first, "col_offset", col))
    start = offset_at(text, lineno, col)
    # Move to the beginning of the line so leading indentation stays in the chunk.
    if start > 0:
        line_start = text.rfind("\n", 0, start) + 1
        start = line_start
    end = offset_at(text, end_lineno, end_col)
    if end < len(text) and text[end] == "\n":
        end += 1
    return Span(start=start, end=max(end, start), name=name)


def _atomic_units(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Абзацы, таблицы и списки внутри сегмента — неделимые куски, пока они не длиннее порога."""
    subset = text[start:end]
    offset = start
    lines: list[tuple[int, int, str]] = []
    for raw in subset.splitlines(keepends=True):
        lines.append((offset, offset + len(raw), raw))
        offset += len(raw)
    if not lines and end > start:
        return [(start, end)]

    units: list[tuple[int, int]] = []
    index = 0
    while index < len(lines):
        line_start, line_end, raw = lines[index]
        body = raw.rstrip("\n")
        if TABLE_RE.match(body):
            last = line_end
            index += 1
            while index < len(lines) and TABLE_RE.match(lines[index][2].rstrip("\n")):
                last = lines[index][1]
                index += 1
            units.append((line_start, last))
            continue
        if LIST_RE.match(body):
            last = line_end
            index += 1
            while index < len(lines):
                nxt = lines[index][2].rstrip("\n")
                if LIST_RE.match(nxt) or (nxt.startswith("  ") and nxt.strip()):
                    last = lines[index][1]
                    index += 1
                    continue
                if not nxt.strip():
                    look = index + 1
                    while look < len(lines) and not lines[look][2].strip():
                        look += 1
                    if look < len(lines) and LIST_RE.match(lines[look][2].rstrip("\n")):
                        last = lines[index][1]
                        index += 1
                        continue
                    break
                break
            units.append((line_start, last))
            continue
        last = line_end
        index += 1
        while index < len(lines):
            nxt_end = lines[index][1]
            nxt = lines[index][2].rstrip("\n")
            if not nxt.strip() or TABLE_RE.match(nxt) or LIST_RE.match(nxt):
                break
            last = nxt_end
            index += 1
        while index < len(lines) and not lines[index][2].strip():
            last = lines[index][1]
            index += 1
        units.append((line_start, last))
    if units and units[-1][1] < end:
        units[-1] = (units[-1][0], end)
    if units and units[0][0] > start:
        units[0] = (start, units[0][1])
    return [item for item in units if item[1] > item[0]]


def _find_sentence_cut(text: str, start: int, target: int) -> int:
    window_start = max(start + 1, target - 160)
    fallback = 0
    for pos in range(target, window_start - 1, -1):
        if pos <= start or pos > len(text):
            continue
        prev = text[pos - 1]
        closed = prev in "»\"')”’]" and pos >= 2 and text[pos - 2] in ".!?…"
        if prev in ".!?…" or closed:
            if pos == len(text) or text[pos].isspace():
                cut = pos
                while cut < len(text) and text[cut] in " \t":
                    cut += 1
                return cut
        if prev == "\n" and fallback == 0:
            fallback = pos
    return fallback


def _split_long_unit(text: str, start: int, end: int, max_size: int) -> list[tuple[int, int]]:
    if end - start <= max_size:
        return [(start, end)]
    windows: list[tuple[int, int]] = []
    cursor = start
    while cursor < end:
        target = min(cursor + max_size, end)
        if target >= end:
            windows.append((cursor, end))
            break
        cut = _find_sentence_cut(text, cursor, target)
        if cut <= cursor:
            cut = snap_end(text, cursor, target)
        if cut <= cursor:
            cut = min(cursor + max_size, end)
        windows.append((cursor, cut))
        cursor = cut
    return windows


def _section_windows(start: int, end: int, text: str, max_size: int) -> list[tuple[int, int]]:
    if end - start <= max_size:
        return [(start, end)]
    packed: list[tuple[int, int]] = []
    bucket_start = start
    bucket_end = start
    for unit_start, unit_end in _atomic_units(text, start, end):
        unit_len = unit_end - unit_start
        if bucket_end == bucket_start:
            if unit_len <= max_size:
                bucket_start, bucket_end = unit_start, unit_end
            else:
                packed.extend(_split_long_unit(text, unit_start, unit_end, max_size))
                bucket_start = bucket_end = unit_end
            continue
        if unit_end - bucket_start <= max_size:
            bucket_end = unit_end
            continue
        packed.append((bucket_start, bucket_end))
        if unit_len <= max_size:
            bucket_start, bucket_end = unit_start, unit_end
        else:
            packed.extend(_split_long_unit(text, unit_start, unit_end, max_size))
            bucket_start = bucket_end = unit_end
    if bucket_end > bucket_start:
        packed.append((bucket_start, bucket_end))
    return packed or [(start, end)]


def _cover_segments(length: int, nodes: list[Span]) -> list[tuple[int, int, str]]:
    ordered = sorted(nodes, key=lambda item: (item.start, -item.end, item.name))
    # Keep outermost top-level ranges; methods are used only as names, not as extra cuts
    # unless we expand a long class later.
    top: list[Span] = []
    for span in ordered:
        if top and span.start < top[-1].end and span.end <= top[-1].end:
            continue
        top.append(span)
    segments: list[tuple[int, int, str]] = []
    cursor = 0
    for span in top:
        if span.start > cursor:
            segments.append((cursor, span.start, "преамбула" if cursor == 0 else "между определениями"))
        segments.append((span.start, span.end, span.name))
        cursor = max(cursor, span.end)
    if cursor < length:
        segments.append((cursor, length, "окончание файла" if cursor else "файл"))
    return [item for item in segments if item[1] > item[0]]



def _is_blank_or_heading_only(text: str, start: int, end: int) -> bool:
    body = text[start:end].strip()
    if not body:
        return True
    for line in body.splitlines():
        if not line.strip():
            continue
        if not HEADING_RE.match(line):
            return False
    return True


def merge_empty_segments(text: str, segments: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Пустые и заголовочные куски без тела присоединяются к соседнему сегменту."""
    items = list(segments)
    merged: list[tuple[int, int, str]] = []
    index = 0
    while index < len(items):
        start, end, name = items[index]
        if _is_blank_or_heading_only(text, start, end) and index + 1 < len(items):
            next_start, next_end, next_name = items[index + 1]
            if not text[start:end].strip():
                items[index + 1] = (start, next_end, next_name)
            else:
                combined = next_name if next_name.startswith(name) else f"{name} / {next_name}"
                items[index + 1] = (start, next_end, combined)
            index += 1
            continue
        if _is_blank_or_heading_only(text, start, end) and merged:
            prev_start, _, prev_name = merged[-1]
            merged[-1] = (prev_start, end, prev_name)
            index += 1
            continue
        if end > start:
            merged.append((start, end, name))
        index += 1
    return merged


def _markdown_segments(text: str) -> list[tuple[int, int, str]]:
    headings = heading_spans(text)
    if not headings:
        return [(0, len(text), "документ")]
    segments: list[tuple[int, int, str]] = []
    if headings[0].start > 0:
        segments.append((0, headings[0].start, "начало"))
    for index, span in enumerate(headings):
        end = headings[index + 1].start if index + 1 < len(headings) else len(text)
        segments.append((span.start, end, section_name_at(text, span.start, span.name)))
    return merge_empty_segments(text, [item for item in segments if item[1] > item[0]])


def _pdf_segments(document: Document) -> list[tuple[int, int, str]]:
    if not document.pages:
        return _markdown_segments(document.text)
    segments: list[tuple[int, int, str]] = []
    for page in document.pages:
        page_text = document.text[page.start:page.end]
        inner = _markdown_segments(page_text)
        if inner and not (len(inner) == 1 and inner[0][2] in {"документ", "начало"}):
            for start, end, name in inner:
                label = f"Страница {page.page} / {name}" if name not in {"документ", "начало"} else f"Страница {page.page}"
                segments.append((page.start + start, page.start + end, label))
        else:
            segments.append((page.start, page.end, f"Страница {page.page}"))
    return merge_empty_segments(document.text, [item for item in segments if item[1] > item[0]])


def _code_segments(text: str) -> list[tuple[int, int, str]]:
    defs = python_definition_spans(text)
    if not defs:
        return [(0, len(text), "файл")]
    segments = _cover_segments(len(text), defs)
    expanded: list[tuple[int, int, str]] = []
    methods_by_class: dict[str, list[Span]] = {}
    for span in defs:
        if "." in span.name:
            methods_by_class.setdefault(span.name.split(".", 1)[0], []).append(span)
    for start, end, name in segments:
        methods = methods_by_class.get(name, [])
        length = end - start
        if methods and length > STRUCTURAL_MAX:
            inner = _cover_segments_in_range(start, end, methods, class_name=name)
            expanded.extend(inner)
        else:
            expanded.append((start, end, name))
    return merge_empty_segments(text, expanded)


def _cover_segments_in_range(
    start: int,
    end: int,
    methods: list[Span],
    class_name: str,
) -> list[tuple[int, int, str]]:
    pieces: list[tuple[int, int, str]] = []
    cursor = start
    for span in sorted(methods, key=lambda item: item.start):
        method_start = max(span.start, start)
        method_end = min(span.end, end)
        if method_end <= method_start:
            continue
        if method_start > cursor:
            label = f"{class_name} (описание)" if cursor == start else f"{class_name} (между методами)"
            pieces.append((cursor, method_start, label))
        pieces.append((method_start, method_end, span.name))
        cursor = max(cursor, method_end)
    if cursor < end:
        pieces.append((cursor, end, f"{class_name} (окончание)"))
    return [item for item in pieces if item[1] > item[0]]


def segments_for(document: Document) -> list[tuple[int, int, str]]:
    if document.kind == "code":
        return _code_segments(document.text)
    if document.kind == "pdf":
        return _pdf_segments(document)
    return _markdown_segments(document.text)


def _make_chunk(
    document: Document,
    strategy: str,
    index: int,
    start: int,
    end: int,
    section: str,
) -> Chunk:
    return Chunk(
        chunk_id=f"{strategy}:{document.source}:{index:04d}",
        source=document.source,
        title=document.title,
        file=document.file,
        section=section or "начало",
        strategy=strategy,
        start=start,
        end=end,
        text=document.text[start:end],
        kind=document.kind,
    )


def chunk_fixed(document: Document, size: int = FIXED_SIZE, overlap: int = FIXED_OVERLAP) -> list[Chunk]:
    chunks: list[Chunk] = []
    fallback = document.title or document.file
    for start, end in iter_fixed_windows(document.text, size=size, overlap=overlap):
        if document.kind == "code":
            section = _code_section_at(document.text, start, fallback)
        elif document.kind == "pdf" and document.pages:
            page = next((item for item in document.pages if item.start <= start < item.end), None)
            heading = section_name_at(document.text, start, "")
            if page and heading and heading not in {"начало", "документ"}:
                section = f"Страница {page.page} / {heading}"
            elif page:
                section = f"Страница {page.page}"
            else:
                section = heading or fallback
        else:
            section = section_name_at(document.text, start, fallback)
        chunks.append(_make_chunk(document, STRATEGY_FIXED, len(chunks) + 1, start, end, section))
    return chunks


def _code_section_at(text: str, pos: int, fallback: str) -> str:
    inside = [
        span
        for span in python_definition_spans(text)
        if span.start <= pos < span.end
    ]
    if inside:
        inside.sort(key=lambda item: (item.end - item.start, -item.start))
        return inside[0].name
    return fallback


def chunk_structural(document: Document, max_section: int = STRUCTURAL_MAX) -> list[Chunk]:
    chunks: list[Chunk] = []
    limit = CODE_MAX if document.kind == "code" and max_section == STRUCTURAL_MAX else max_section
    for start, end, section in segments_for(document):
        for piece_start, piece_end in _section_windows(start, end, document.text, limit):
            chunks.append(
                _make_chunk(document, STRATEGY_STRUCTURAL, len(chunks) + 1, piece_start, piece_end, section)
            )
    return chunks


def chunk_documents(
    documents: list[Document],
    strategy: str,
    size: int = FIXED_SIZE,
    overlap: int = FIXED_OVERLAP,
    max_section: int = STRUCTURAL_MAX,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    for document in documents:
        if strategy == STRATEGY_FIXED:
            chunks.extend(chunk_fixed(document, size=size, overlap=overlap))
        elif strategy == STRATEGY_STRUCTURAL:
            chunks.extend(chunk_structural(document, max_section=max_section))
        else:
            raise ValueError(f"Неизвестная стратегия: {strategy}")
    return chunks
