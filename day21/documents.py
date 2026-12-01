"""Загрузка учебного корпуса дня 21: markdown, код и PDF."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
CORPUS_DIR = ROOT / "corpus"
PAGE_CHARS = 1800
TEXT_SUFFIXES = {".md", ".txt", ".py", ".pdf"}


@dataclass(frozen=True)
class PageSpan:
    page: int
    start: int
    end: int


@dataclass(frozen=True)
class Document:
    source: str
    title: str
    file: str
    kind: str
    text: str
    pages: tuple[PageSpan, ...] = ()

    @property
    def char_length(self) -> int:
        return len(self.text)


def first_heading(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("<!--") or stripped.startswith("# Учебный корпус дня 21."):
            continue
        if stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            if title:
                return title
    return fallback


def extract_pdf(path: Path) -> tuple[str, tuple[PageSpan, ...]]:
    reader = PdfReader(str(path))
    parts: list[str] = []
    spans: list[PageSpan] = []
    cursor = 0
    for number, page in enumerate(reader.pages, 1):
        text = (page.extract_text() or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            continue
        if parts:
            previous = spans[-1]
            spans[-1] = PageSpan(page=previous.page, start=previous.start, end=previous.end + 2)
            cursor += 2
        start = cursor
        parts.append(text)
        cursor += len(text)
        spans.append(PageSpan(page=number, start=start, end=cursor))
    return "\n\n".join(parts), tuple(spans)


def load_document(path: Path, corpus_dir: Path = CORPUS_DIR) -> Document:
    rel = path.relative_to(corpus_dir).as_posix()
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        text, pages = extract_pdf(path)
        kind = "pdf"
    else:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
        pages = ()
        kind = "code" if suffix == ".py" else "markdown"
    return Document(
        source=rel,
        title=first_heading(text, path.stem),
        file=path.name,
        kind=kind,
        text=text,
        pages=pages,
    )


def iter_corpus_files(corpus_dir: Path = CORPUS_DIR) -> list[Path]:
    files = [
        path
        for path in corpus_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES and not path.name.startswith(".")
    ]
    return sorted(files, key=lambda path: path.relative_to(corpus_dir).as_posix())


def load_corpus(corpus_dir: Path = CORPUS_DIR) -> list[Document]:
    if not corpus_dir.is_dir():
        raise FileNotFoundError(f"Нет папки корпуса: {corpus_dir}")
    documents = [load_document(path, corpus_dir) for path in iter_corpus_files(corpus_dir)]
    if not documents:
        raise ValueError(f"Корпус пуст: {corpus_dir}")
    return documents


def corpus_stats(documents: list[Document]) -> dict:
    types = Counter(item.kind for item in documents)
    characters = sum(item.char_length for item in documents)
    return {
        "file_count": len(documents),
        "characters": characters,
        "pages_approx": round(characters / PAGE_CHARS, 1),
        "page_chars": PAGE_CHARS,
        "types": dict(types),
        "files": [
            {
                "source": item.source,
                "title": item.title,
                "kind": item.kind,
                "characters": item.char_length,
                "pages": len(item.pages) if item.pages else None,
            }
            for item in documents
        ],
    }
