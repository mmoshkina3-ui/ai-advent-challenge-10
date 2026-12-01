"""Проверка индексации дня 21: python -m unittest test_index.py

Сеть и модель эмбеддингов не нужны: векторы в тестах строятся заглушкой HashEmbedder.
"""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from chunking import (
    FIXED_OVERLAP,
    FIXED_SIZE,
    STRATEGY_FIXED,
    STRATEGY_STRUCTURAL,
    Chunk,
    chunk_documents,
    chunk_fixed,
    chunk_structural,
    iter_fixed_windows,
)
from documents import CORPUS_DIR, Document, corpus_stats, extract_pdf, load_corpus, load_document
from embeddings import HashEmbedder, cosine, l2_normalize
from quality import (
    analyze_chunk,
    at_sentence_boundary,
    build_structure,
    compare_strategies,
)
from store import ChunkIndex, build_index, pack_vector, unpack_vector


def make_doc(text: str, source: str = "sample.md", kind: str = "markdown") -> Document:
    return Document(source=source, title="Образец", file=Path(source).name, kind=kind, text=text)


ARTICLE = """# Введение

Первое предложение введения достаточно длинное, чтобы его было видно. Второе предложение тоже здесь.

## Таблица метрик

Ниже сводка по запускам.

| Шаг | Значение | Комментарий |
| --- | --- | --- |
| 1 | 24 | сумма событий |
| 2 | 9 | последний запуск |

После таблицы идёт обычный абзац с выводом.

## Список шагов

Сначала короткое предложение.

- найти заметки в корпусе
- собрать сводку по периоду
- сохранить отчёт в файл

Конец раздела про список и ещё одно предложение.
"""

CODE = '''"""Модуль для тестов нарезки."""

from __future__ import annotations


def greet(name: str) -> str:
    message = f"Привет, {name}"
    return message


class Counter:
    def __init__(self) -> None:
        self.value = 0

    def inc(self, step: int = 1) -> int:
        self.value += step
        return self.value


def unused() -> None:
    total = 0
    for item in range(10):
        total += item
    return None
'''


class ChunkingTests(unittest.TestCase):
    def test_fixed_windows_respect_size_and_overlap(self) -> None:
        text = ("слово " * 200).strip()
        windows = list(iter_fixed_windows(text, size=80, overlap=20))
        self.assertGreater(len(windows), 2)
        for start, end in windows:
            self.assertLessEqual(end - start, 80 + 1)
            self.assertGreater(end, start)
        for (start, end), (nxt, _) in zip(windows, windows[1:]):
            self.assertGreaterEqual(end - nxt, 15)
            self.assertLess(nxt, end)

    def test_fixed_chunks_have_metadata(self) -> None:
        document = make_doc(ARTICLE)
        chunks = chunk_fixed(document, size=180, overlap=40)
        self.assertGreater(len(chunks), 2)
        for index, chunk in enumerate(chunks, 1):
            self.assertTrue(chunk.chunk_id.startswith("fixed:"))
            self.assertEqual(chunk.source, "sample.md")
            self.assertEqual(chunk.title, "Образец")
            self.assertEqual(chunk.file, "sample.md")
            self.assertTrue(chunk.section)
            self.assertEqual(chunk.strategy, STRATEGY_FIXED)
            self.assertEqual(chunk.text, ARTICLE[chunk.start:chunk.end])
            self.assertEqual(chunk.char_length, len(chunk.text))
            self.assertEqual(chunk.chunk_id, f"fixed:sample.md:{index:04d}")

    def test_structural_splits_markdown_on_headings(self) -> None:
        document = make_doc(ARTICLE)
        chunks = chunk_structural(document, max_section=4000)
        sections = [chunk.section for chunk in chunks]
        self.assertTrue(any("Введение" in item for item in sections))
        self.assertTrue(any("Таблица метрик" in item for item in sections))
        self.assertTrue(any("Список шагов" in item for item in sections))
        table = next(chunk for chunk in chunks if "Таблица метрик" in chunk.section)
        self.assertIn("| Шаг | Значение | Комментарий |", table.text)
        self.assertIn("После таблицы", table.text)
        listing = next(chunk for chunk in chunks if "Список шагов" in chunk.section)
        self.assertIn("- найти заметки в корпусе", listing.text)
        self.assertTrue(listing.text.lstrip().startswith("## Список шагов") or "## Список шагов" in listing.text)

    def test_structural_splits_python_on_functions(self) -> None:
        document = make_doc(CODE, source="sample.py", kind="code")
        chunks = chunk_structural(document, max_section=4000)
        names = {chunk.section for chunk in chunks}
        self.assertIn("greet", names)
        self.assertIn("unused", names)
        greet = next(chunk for chunk in chunks if chunk.section == "greet")
        self.assertIn("def greet", greet.text)
        self.assertIn("return message", greet.text)
        self.assertNotIn("def unused", greet.text)
        unused = next(chunk for chunk in chunks if chunk.section == "unused")
        self.assertIn("def unused", unused.text)

    def test_structural_pdf_splits_by_pages(self) -> None:
        first = "Страница один. Короткий текст первой страницы."
        second = "Страница два. Совсем другой текст второй страницы."
        text = first + "\n\n" + second
        from documents import PageSpan

        document = Document(
            source="note.pdf",
            title="Заметка",
            file="note.pdf",
            kind="pdf",
            text=text,
            pages=(
                PageSpan(page=1, start=0, end=len(first)),
                PageSpan(page=2, start=len(first) + 2, end=len(text)),
            ),
        )
        chunks = chunk_structural(document, max_section=4000)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].section, "Страница 1")
        self.assertEqual(chunks[1].section, "Страница 2")
        self.assertEqual(chunks[0].text, first)
        self.assertEqual(chunks[1].text, second)

    def test_long_section_is_split_but_keeps_section_name(self) -> None:
        body = "Это предложение повторяется много раз, чтобы раздел стал длинным. " * 40
        text = f"# Большой раздел\n\n{body}"
        document = make_doc(text)
        chunks = chunk_structural(document, max_section=200)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all("Большой раздел" in chunk.section for chunk in chunks))


class QualityTests(unittest.TestCase):
    def test_sentence_boundary_helpers(self) -> None:
        text = "Первое предложение. Второе идёт следом."
        self.assertTrue(at_sentence_boundary(text, 0))
        self.assertTrue(at_sentence_boundary(text, len(text)))
        period = text.index(".") + 1
        if period < len(text) and text[period] == " ":
            self.assertTrue(at_sentence_boundary(text, period + 1))
        mid = text.index("предложение") + 4
        self.assertFalse(at_sentence_boundary(text, mid))

    def test_fixed_breaks_sentence_function_table_and_list(self) -> None:
        article = make_doc(ARTICLE)
        chunks = chunk_fixed(article, size=160, overlap=30)
        flags = [analyze_chunk(chunk, article) for chunk in chunks]
        self.assertTrue(any(item.breaks_sentence for item in flags))
        self.assertTrue(any(item.breaks_table for item in flags))
        self.assertTrue(any(item.breaks_list for item in flags))

        code = make_doc(CODE, source="sample.py", kind="code")
        code_chunks = chunk_fixed(code, size=120, overlap=20)
        code_flags = [analyze_chunk(chunk, code) for chunk in code_chunks]
        self.assertTrue(any(item.breaks_function for item in code_flags))
        self.assertTrue(any(item.code_without_signature for item in code_flags))

    def test_structural_keeps_table_list_and_function_intact(self) -> None:
        article = make_doc(ARTICLE)
        chunks = chunk_structural(article, max_section=4000)
        flags = [analyze_chunk(chunk, article) for chunk in chunks]
        self.assertFalse(any(item.breaks_table for item in flags))
        self.assertFalse(any(item.breaks_list for item in flags))
        self.assertFalse(any(item.orphan_heading for item in flags))
        self.assertFalse(any(item.missing_heading for item in flags))

        code = make_doc(CODE, source="sample.py", kind="code")
        code_chunks = chunk_structural(code, max_section=4000)
        code_flags = [analyze_chunk(chunk, code) for chunk in code_chunks]
        self.assertFalse(any(item.breaks_function for item in code_flags))
        self.assertFalse(any(item.code_without_signature for item in code_flags))

    def test_orphan_and_missing_heading(self) -> None:
        text = "# Заголовок\n\nТекст раздела, который должен идти сразу после заголовка.\n"
        document = make_doc(text)
        orphan = Chunk(
            chunk_id="x:1",
            source=document.source,
            title=document.title,
            file=document.file,
            section="Заголовок",
            strategy="fixed",
            start=0,
            end=text.index("\n"),
            text=text[: text.index("\n")],
            kind="markdown",
        )
        body_start = text.index("Текст")
        missing = Chunk(
            chunk_id="x:2",
            source=document.source,
            title=document.title,
            file=document.file,
            section="Заголовок",
            strategy="fixed",
            start=body_start,
            end=len(text),
            text=text[body_start:],
            kind="markdown",
        )
        self.assertTrue(analyze_chunk(orphan, document).orphan_heading)
        self.assertTrue(analyze_chunk(missing, document).missing_heading)
        whole = chunk_structural(document, max_section=4000)[0]
        flags = analyze_chunk(whole, document)
        self.assertFalse(flags.orphan_heading)
        self.assertFalse(flags.missing_heading)

    def test_compare_is_deterministic(self) -> None:
        documents = [make_doc(ARTICLE), make_doc(CODE, source="sample.py", kind="code")]
        by_strategy = {
            STRATEGY_FIXED: chunk_documents(documents, STRATEGY_FIXED, size=160, overlap=30),
            STRATEGY_STRUCTURAL: chunk_documents(documents, STRATEGY_STRUCTURAL, max_section=4000),
        }
        first = compare_strategies(documents, by_strategy)
        second = compare_strategies(documents, by_strategy)
        self.assertEqual(first["strategies"], second["strategies"])
        fixed = first["strategies"][STRATEGY_FIXED]
        structural = first["strategies"][STRATEGY_STRUCTURAL]
        self.assertGreater(fixed["breaks"]["any"], structural["breaks"]["any"])
        self.assertGreater(fixed["lost_context"]["any"], structural["lost_context"]["any"])


class StoreTests(unittest.TestCase):
    def test_pack_roundtrip(self) -> None:
        vector = l2_normalize([0.1, -0.2, 0.3, 0.4])
        restored = unpack_vector(pack_vector(vector))
        self.assertEqual(len(restored), len(vector))
        for left, right in zip(vector, restored):
            self.assertAlmostEqual(left, right, places=6)

    def test_save_load_and_search_with_stub_embeddings(self) -> None:
        documents = [make_doc(ARTICLE)]
        chunks = chunk_structural(documents[0], max_section=4000)
        embedder = HashEmbedder(dim=32)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "structural.sqlite"
            built = build_index(chunks, embedder, path, extra_meta={"test": True})
            self.assertTrue(path.is_file())
            loaded = ChunkIndex.load(path)
            self.assertEqual(loaded.meta["model"], "hash-stub")
            self.assertEqual(loaded.meta["chunk_count"], len(chunks))
            self.assertEqual(len(loaded.chunks), len(chunks))
            self.assertEqual(loaded.chunks[0].text, chunks[0].text)
            self.assertEqual(loaded.chunks[0].section, chunks[0].section)
            self.assertEqual(len(loaded.vectors[0]), 32)
            # Повторная загрузка не требует эмбеддера для чтения векторов.
            target = next(chunk for chunk in chunks if "Таблица метрик" in chunk.section)
            hits = loaded.search_text(target.text, embedder, k=3)
            self.assertEqual(hits[0].chunk_id, target.chunk_id)
            self.assertGreater(hits[0].score, 0.99)
            self.assertTrue(all(hasattr(hit, "source") and hit.file for hit in hits))
            # Файл можно открыть обычным sqlite3 на любой ОС.
            connection = sqlite3.connect(path)
            try:
                count = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
                self.assertEqual(count, len(chunks))
            finally:
                connection.close()
            self.assertEqual(built.size, loaded.size)


class CorpusTests(unittest.TestCase):
    def test_corpus_has_enough_pages_and_mixed_types(self) -> None:
        documents = load_corpus(CORPUS_DIR)
        stats = corpus_stats(documents)
        kinds = {item.kind for item in documents}
        self.assertGreaterEqual(stats["characters"], 20 * 1800)
        self.assertGreaterEqual(stats["pages_approx"], 20)
        self.assertIn("markdown", kinds)
        self.assertIn("code", kinds)
        self.assertIn("pdf", kinds)
        pdfs = [item for item in documents if item.kind == "pdf"]
        self.assertGreaterEqual(len(pdfs), 1)
        self.assertTrue(all(item.pages and item.text.strip() for item in pdfs))

    def test_pdf_extractor_reads_committed_file(self) -> None:
        path = CORPUS_DIR / "pdf" / "day02-format.pdf"
        text, pages = extract_pdf(path)
        self.assertGreater(len(pages), 1)
        self.assertIn("Формат", text)
        self.assertGreater(len(text), 1000)
        loaded = load_document(path, CORPUS_DIR)
        self.assertEqual(loaded.kind, "pdf")
        self.assertEqual(loaded.text, text)

    def test_cosine_of_normalized_equal_vectors(self) -> None:
        vector = l2_normalize([1.0, 2.0, 3.0])
        self.assertAlmostEqual(cosine(vector, vector), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
