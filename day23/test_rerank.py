"""Проверка RAG дня 23: python -m unittest test_rerank.py

Живая модель, ключ и индекс дня 21 не нужны: чат, поиск и эмбеддер подменяются заглушками.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

import agent as agent_mod
from agent import (
    SYSTEM_RAG,
    ChatClient,
    RagAgent,
    build_context,
    build_rag_messages,
    format_hit,
    payload_for_print,
)
from eval import (
    ERROR_GENERATION,
    ERROR_RETRIEVAL,
    answer_is_correct,
    count_junk,
    evaluate_answer,
    is_junk_chunk,
    needed_chunk_found,
)
from fuse import reciprocal_rank_fusion, rrf_score
from hits import RankedHit, ranked_from_any
from lexical import BM25Index, identifier_tokens, stem_russian, tokenize
from questions import QUESTIONS, get_questions
from rerank import (
    filter_by_threshold,
    filter_hybrid,
    has_identifier_overlap,
    overlap_ratio,
    rerank_fused,
    rerank_hits,
    take_top,
    take_top_full,
)
from retrieve import RetrieveConfig, Retriever
from rewrite import REWRITE_SYSTEM, build_rewrite_messages, merge_search_queries, parse_rewrite
from hits import replace_hit
from settings import SCORE_THRESHOLD, TOP_K_AFTER, TOP_K_BEFORE


def sample_hit(**overrides: Any) -> RankedHit:
    data = {
        "chunk_id": "structural:articles/day20-orchestration.md:0007",
        "source": "articles/day20-orchestration.md",
        "title": "День 20. Orchestration MCP",
        "file": "day20-orchestration.md",
        "section": "Живые прогоны",
        "strategy": "structural",
        "start": 0,
        "end": 120,
        "char_length": 80,
        "kind": "markdown",
        "score": 0.62,
        "vector_score": 0.62,
        "text": "бриф, код ORCH-20-BRIEF. 4 запуска, сумма событий 24.",
        "origins": ("vector",),
    }
    data.update(overrides)
    return ranked_from_any(data)


class StubChat:
    def __init__(self, answers: list[str] | None = None) -> None:
        self.answers = list(answers or ["заглушка"])
        self.calls: list[list[dict[str, str]]] = []
        self.last_payload: dict | None = None
        self.model = "stub"

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        self.last_payload = {"model": self.model, "messages": messages, "temperature": 0}
        if not self.answers:
            return ""
        if len(self.answers) == 1:
            return self.answers[0]
        return self.answers.pop(0)


class StubEmbedder:
    model_name = "stub"
    dim = 2

    def embed_query(self, text: str) -> list[float]:
        lowered = (text or "").lower()
        if "empty" in lowered or "is_search_empty" in lowered:
            return [1.0, 0.0]
        if "orch" in lowered or "бриф" in lowered:
            return [0.0, 1.0]
        return [0.2, 0.2]


class StubIndex:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.chunks = []
        self.vectors = []
        self.queries: list[tuple[str, int]] = []
        for item in records:
            chunk = SimpleNamespace(
                chunk_id=item["chunk_id"],
                source=item["source"],
                title=item.get("title", ""),
                file=item.get("file", ""),
                section=item.get("section", ""),
                strategy=item.get("strategy", "structural"),
                start=item.get("start", 0),
                end=item.get("end", 0),
                char_length=len(item.get("text") or ""),
                kind=item.get("kind", "text"),
                text=item["text"],
            )
            self.chunks.append(chunk)
            self.vectors.append(list(item["vector"]))

    def search_text(self, query: str, embedder: Any, k: int = 5) -> list[dict[str, Any]]:
        self.queries.append((query, k))
        query_vec = embedder.embed_query(query)
        scored = []
        for chunk, vector in zip(self.chunks, self.vectors):
            score = sum(a * b for a, b in zip(query_vec, vector))
            scored.append((score, chunk, vector))
        scored.sort(key=lambda item: item[0], reverse=True)
        hits = []
        for score, chunk, _vector in scored[:k]:
            hits.append(
                {
                    "chunk_id": chunk.chunk_id,
                    "source": chunk.source,
                    "title": chunk.title,
                    "file": chunk.file,
                    "section": chunk.section,
                    "strategy": chunk.strategy,
                    "start": chunk.start,
                    "end": chunk.end,
                    "char_length": chunk.char_length,
                    "kind": chunk.kind,
                    "text": chunk.text,
                    "score": score,
                }
            )
        return hits


def sample_index() -> StubIndex:
    return StubIndex(
        [
            {
                "chunk_id": "c-brief",
                "source": "articles/day20-orchestration.md",
                "title": "День 20",
                "section": "Живые прогоны",
                "text": "бриф, код ORCH-20-BRIEF",
                "vector": [0.0, 1.0],
            },
            {
                "chunk_id": "c-empty",
                "source": "code/pipeline.py",
                "title": "pipeline.py",
                "section": "is_search_empty",
                "text": "def is_search_empty(payload): return payload.get('empty') is True",
                "vector": [0.05, 0.1],
            },
            {
                "chunk_id": "c-noise",
                "source": "articles/day05-models.md",
                "title": "День 5",
                "section": "начало",
                "text": "сравнение моделей и общие рассуждения без нужных идентификаторов",
                "vector": [0.4, 0.4],
            },
        ]
    )


class PromptTests(unittest.TestCase):
    def test_context_includes_metadata(self) -> None:
        text = build_context([sample_hit()])
        for needle in (
            "chunk_id=structural:articles/day20-orchestration.md:0007",
            "source=articles/day20-orchestration.md",
            "title=День 20. Orchestration MCP",
            "section=Живые прогоны",
            "ORCH-20-BRIEF",
        ):
            self.assertIn(needle, text)

    def test_rag_prompt_forbids_invention(self) -> None:
        messages = build_rag_messages("Какой код в брифе?", [sample_hit()])
        self.assertEqual(messages[0]["content"], SYSTEM_RAG)
        self.assertIn("не выдумывай", messages[0]["content"].lower())
        self.assertIn("дословно", messages[0]["content"].lower())
        self.assertIn("ORCH-20-BRIEF", messages[1]["content"])
        self.assertIn("Вопрос: Какой код в брифе?", messages[1]["content"])
        self.assertIn("скопируй дословно", messages[1]["content"].lower())

    def test_empty_hits_are_honest(self) -> None:
        messages = build_rag_messages("Какой код в брифе?", [])
        self.assertIn("(чанков нет)", messages[1]["content"])
        self.assertNotIn("ORCH-20-BRIEF", messages[1]["content"])


class RewriteTests(unittest.TestCase):
    def test_rewrite_prompt_asks_for_query_not_answer(self) -> None:
        messages = build_rewrite_messages("Какая функция считает поиск пустым?")
        self.assertEqual(messages[0]["content"], REWRITE_SYSTEM)
        joined = "\n".join(item["content"] for item in messages).lower()
        self.assertIn("не отвечай", joined)
        self.assertIn("поисковый запрос", joined)
        self.assertIn("дословно", joined)
        self.assertIn("какая функция считает поиск пустым?", messages[1]["content"].lower())

    def test_parse_rewrite_strips_quotes_and_prefix(self) -> None:
        self.assertEqual(parse_rewrite('Запрос: "is_search_empty empty hits count"', "q"), "is_search_empty empty hits count")
        self.assertEqual(parse_rewrite("«notes-pipeline mcp memory»", "q"), "notes-pipeline mcp memory")

    def test_parse_rewrite_falls_back_on_empty_or_long(self) -> None:
        self.assertEqual(parse_rewrite("", "исходный вопрос"), "исходный вопрос")
        self.assertEqual(parse_rewrite("   \n  ", "исходный вопрос"), "исходный вопрос")
        self.assertEqual(parse_rewrite("x" * 600, "исходный вопрос"), "исходный вопрос")

    def test_parse_rewrite_takes_first_line(self) -> None:
        raw = "is_search_empty\nВот ещё объяснение, его брать не нужно"
        self.assertEqual(parse_rewrite(raw, "q"), "is_search_empty")

    def test_merge_search_queries_keeps_identifiers_from_original(self) -> None:
        merged = merge_search_queries(
            "Какой маркер __empty__ включает пустой поиск?",
            "день 19 пустой поиск empty",
        )
        self.assertIn("__empty__", merged)
        self.assertIn("день 19 пустой поиск empty", merged)
        self.assertIn("Какой маркер", merged)

    def test_rewrite_prompt_asks_to_keep_identifiers(self) -> None:
        messages = build_rewrite_messages("Что делает __empty__?")
        joined = "\n".join(item["content"] for item in messages).lower()
        self.assertIn("__empty__", messages[1]["content"])
        self.assertIn("дословно", joined)


class LexicalTests(unittest.TestCase):
    def test_tokenize_keeps_identifiers(self) -> None:
        tokens = tokenize("Функция is_search_empty и маркер __empty__ плюс gemma-4-31b-it:free и 97.5")
        self.assertIn("is_search_empty", tokens)
        self.assertIn("__empty__", tokens)
        self.assertIn("empty", tokens)
        self.assertIn("gemma-4-31b-it:free", tokens)
        self.assertIn("gemma", tokens)
        self.assertIn("97.5", tokens)

    def test_tokenize_stems_russian_and_keeps_hyphen_parts(self) -> None:
        self.assertEqual(stem_russian("пустого"), "пуст")
        self.assertEqual(stem_russian("пустой"), "пуст")
        self.assertEqual(stem_russian("маркерами"), "маркер")
        tokens = tokenize("маркерами пустого поиска notes-pipeline")
        self.assertIn("пуст", tokens)
        self.assertIn("поиск", tokens)
        self.assertIn("маркер", tokens)
        self.assertIn("notes-pipeline", tokens)
        self.assertIn("notes", tokens)

    def test_identifier_tokens_detect_special_forms(self) -> None:
        found = identifier_tokens("смотри is_search_empty и HTTP 400")
        self.assertIn("is_search_empty", found)
        self.assertIn("400", found)

    def test_bm25_ranks_exact_function_name_first(self) -> None:
        index = BM25Index(
            [
                ("noise", "агент ищет заметки и строит сводку по документам"),
                ("target", "def is_search_empty(payload): return payload.get('empty') is True"),
                ("other", "PipelineGuard останавливает цепочку на search"),
            ]
        )
        hits = index.search("is_search_empty empty hits count", k=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0].doc_id, "target")
        self.assertGreater(hits[0].score, 0)
        self.assertNotEqual(hits[0].doc_id, "noise")

    def test_bm25_empty_query_returns_nothing(self) -> None:
        index = BM25Index([("a", "hello world")])
        self.assertEqual(index.search("   ", k=3), [])

    def test_bm25_rejects_non_positive_k(self) -> None:
        index = BM25Index([("a", "hello world")])
        with self.assertRaises(ValueError):
            index.search("hello", k=0)


class FuseTests(unittest.TestCase):
    def test_rrf_prefers_item_present_in_both_lists(self) -> None:
        vector = [
            sample_hit(chunk_id="a", text="a", score=0.9, vector_score=0.9),
            sample_hit(chunk_id="b", text="b", score=0.8, vector_score=0.8),
        ]
        lexical = [
            sample_hit(chunk_id="c", text="c", score=4.0, lexical_score=4.0, origins=("lexical",)),
            sample_hit(chunk_id="b", text="b", score=3.0, lexical_score=3.0, origins=("lexical",)),
        ]
        fused = reciprocal_rank_fusion([vector, lexical], k=60)
        self.assertEqual(fused[0].chunk_id, "b")
        self.assertAlmostEqual(fused[0].rrf_score or 0, rrf_score(2, 60) + rrf_score(2, 60))
        self.assertIn("vector", fused[0].origins)
        self.assertIn("lexical", fused[0].origins)

    def test_rrf_score_rejects_bad_rank(self) -> None:
        with self.assertRaises(ValueError):
            rrf_score(0, 60)


class FilterRerankTests(unittest.TestCase):
    def test_threshold_drops_low_cosine_and_can_be_empty(self) -> None:
        hits = [
            sample_hit(chunk_id="keep", vector_score=0.62, score=0.62),
            sample_hit(chunk_id="drop", vector_score=0.20, score=0.20, text="шум"),
        ]
        kept = filter_by_threshold(hits, threshold=0.45)
        self.assertEqual([hit.chunk_id for hit in kept], ["keep"])
        self.assertEqual(filter_by_threshold(hits, threshold=0.9), [])

    def test_filter_does_not_backfill(self) -> None:
        hits = [sample_hit(chunk_id="low", vector_score=0.1, score=0.1, text="нет")]
        self.assertEqual(filter_by_threshold(hits, threshold=SCORE_THRESHOLD), [])

    def test_hybrid_filter_keeps_strong_lexical_even_if_cosine_is_low(self) -> None:
        hits = [
            sample_hit(chunk_id="lex", text="def is_search_empty(payload): ...", vector_score=0.2, lexical_score=8.0, origins=("lexical",)),
            sample_hit(chunk_id="weak", text="просто текст", vector_score=0.1, lexical_score=0.2, origins=("lexical",)),
        ]
        kept = filter_hybrid(
            hits,
            threshold=0.45,
            lexical_keep_ratio=0.5,
            lexical_keep_rank=1,
            query="is_search_empty",
        )
        ids = [hit.chunk_id for hit in kept]
        self.assertIn("lex", ids)
        self.assertNotIn("weak", ids)

    def test_rerank_fused_keeps_rrf_ahead_of_cosine(self) -> None:
        low_cosine = sample_hit(
            chunk_id="needed",
            text="маркер __empty__ пустой поиск",
            vector_score=0.40,
            lexical_score=9.0,
            rrf_score=0.04,
            score=0.04,
        )
        high_cosine = sample_hit(
            chunk_id="noise",
            text="общий текст про поиск без маркера",
            vector_score=0.70,
            lexical_score=1.0,
            rrf_score=0.016,
            score=0.016,
        )
        ranked = rerank_fused([high_cosine, low_cosine], "маркеры пустого поиска __empty__")
        self.assertEqual(ranked[0].chunk_id, "needed")

    def test_rerank_promotes_identifier_overlap(self) -> None:
        hits = [
            sample_hit(chunk_id="generic", text="поиск по документам пайплайна", vector_score=0.60, score=0.60),
            sample_hit(chunk_id="exact", text="функция is_search_empty проверяет empty hits count", vector_score=0.55, score=0.55),
        ]
        ranked = rerank_hits(hits, "is_search_empty empty hits")
        self.assertEqual(ranked[0].chunk_id, "exact")
        self.assertTrue(has_identifier_overlap("is_search_empty", "def is_search_empty(payload)"))
        self.assertGreater(overlap_ratio("is_search_empty empty", "is_search_empty empty hits"), 0)

    def test_take_top_and_k_limits(self) -> None:
        hits = [sample_hit(chunk_id=f"c{i}", score=1 - i / 10) for i in range(6)]
        self.assertEqual(len(take_top(hits, 3)), 3)
        with self.assertRaises(ValueError):
            take_top(hits, 0)

    def test_take_top_full_keeps_strong_lexical_and_new_identifier(self) -> None:
        hits = [
            sample_hit(chunk_id="a", text="общий поиск документов", lexical_score=2.0, score=0.06),
            sample_hit(chunk_id="b", text="ещё один общий фрагмент", lexical_score=1.0, score=0.05),
            sample_hit(chunk_id="c", text="снова общий текст без кода", lexical_score=0.8, score=0.04),
            sample_hit(chunk_id="d", text="пояснение без идентификатора", lexical_score=0.7, score=0.035),
            sample_hit(chunk_id="e", text="шумовой чанк про пайплайн", lexical_score=0.5, score=0.034),
            sample_hit(chunk_id="needed-lex", text="def is_search_empty(payload): return True", lexical_score=9.0, score=0.033),
            sample_hit(chunk_id="needed-id", text="маркер __empty__ включает пустой поиск", lexical_score=3.0, score=0.032),
        ]
        chosen = take_top_full(
            hits,
            5,
            query="маркер __empty__ и функция is_search_empty",
            lexical_quota=1,
            identifier_lookahead=3,
        )
        ids = [hit.chunk_id for hit in chosen]
        self.assertGreaterEqual(len(ids), 5)
        self.assertLessEqual(len(ids), 7)
        self.assertIn("needed-lex", ids)
        self.assertIn("needed-id", ids)

    def test_take_top_full_does_not_drop_unique_identifier_already_in_top(self) -> None:
        hits = [
            sample_hit(chunk_id="a", text="общий поиск документов", lexical_score=4.0, score=0.06),
            sample_hit(chunk_id="b", text="ещё один общий фрагмент", lexical_score=3.0, score=0.05),
            sample_hit(chunk_id="c", text="снова общий текст без кода", lexical_score=2.0, score=0.04),
            sample_hit(chunk_id="d", text="пояснение без идентификатора", lexical_score=1.0, score=0.035),
            sample_hit(chunk_id="needed", text="маркер __empty__ включает пустой поиск", lexical_score=2.5, score=0.034),
            sample_hit(chunk_id="noise", text="день 19 и адрес 127.0.0.1", lexical_score=1.5, score=0.033),
        ]
        chosen = take_top_full(hits, 5, query="маркеры пустого поиска дня 19", lexical_quota=2, identifier_lookahead=3)
        ids = [hit.chunk_id for hit in chosen]
        self.assertIn("needed", ids)
        self.assertNotIn("noise", ids)


class EvalTests(unittest.TestCase):
    def test_junk_is_chunk_without_evidence_or_wrong_source(self) -> None:
        spec = {"source_doc": "code/pipeline.py", "evidence": ["is_search_empty"]}
        useful = sample_hit(source="code/pipeline.py", text="def is_search_empty(payload): pass")
        other = sample_hit(source="articles/day19-pipeline.md", text="def is_search_empty в обзоре")
        empty = sample_hit(source="code/pipeline.py", text="класс PipelineGuard")
        self.assertFalse(is_junk_chunk(useful, spec))
        self.assertTrue(is_junk_chunk(other, spec))
        self.assertTrue(is_junk_chunk(empty, spec))
        self.assertEqual(count_junk([useful, other, empty], spec), 2)

    def test_needed_chunk_and_answer(self) -> None:
        spec = {
            "source_doc": "code/pipeline.py",
            "evidence": ["is_search_empty"],
            "must": ["is_search_empty"],
        }
        hits = [sample_hit(source="code/pipeline.py", text="def is_search_empty(payload): pass")]
        self.assertTrue(needed_chunk_found(hits, spec))
        result = evaluate_answer("Нужна функция is_search_empty.", hits, spec)
        self.assertTrue(result["correct"])
        self.assertTrue(result["chunk_found"])
        self.assertEqual(result["junk"], 0)
        missed = evaluate_answer("не знаю", [], spec)
        self.assertFalse(missed["correct"])
        self.assertEqual(missed["error"], ERROR_RETRIEVAL)
        gen = evaluate_answer("не знаю", hits, spec)
        self.assertEqual(gen["error"], ERROR_GENERATION)

    def test_answer_rules_same_as_day22(self) -> None:
        self.assertTrue(answer_is_correct("17 149 токенов, 7 верных из 8", {
            "must": ["17149"],
            "any_of": [["7 из 8", "7 верных"]],
        }))


class QuestionsTests(unittest.TestCase):
    def test_ten_questions_have_expectations_and_sources(self) -> None:
        items = get_questions()
        self.assertEqual(len(items), 10)
        self.assertEqual(len({item["id"] for item in items}), 10)
        self.assertEqual(len(QUESTIONS), 10)
        sources = {item["source_doc"] for item in items}
        self.assertGreaterEqual(len(sources), 6)
        lexical_ids = {item["id"] for item in items if item.get("lexical_target")}
        self.assertIn("q04-is-search-empty", lexical_ids)
        self.assertIn("q05-already-running", lexical_ids)
        self.assertIn("q07-gemma", lexical_ids)
        for item in items:
            self.assertTrue(item["question"].strip())
            self.assertTrue(item["expected"].strip())
            self.assertTrue(item["source_doc"].strip())
            self.assertTrue(item["must"] or item["any_of"] or item["words"])
            self.assertTrue(item["evidence"])


class RetrieveModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index = sample_index()
        self.retriever = Retriever(
            self.index,  # type: ignore[arg-type]
            StubEmbedder(),
            config=RetrieveConfig(k_before=3, k_after=2, score_threshold=0.45, lexical_k=3),
        )

    def test_vector_mode_cuts_to_k_after(self) -> None:
        result = self.retriever.retrieve("код в брифе ORCH-20-BRIEF", mode="vector")
        self.assertEqual(result.mode, "vector")
        self.assertLessEqual(len(result.hits), 2)
        self.assertEqual(self.index.queries[-1], ("код в брифе ORCH-20-BRIEF", 3))
        self.assertEqual(result.hits[0].chunk_id, "c-brief")

    def test_vector_filter_can_drop_everything(self) -> None:
        tight = Retriever(
            self.index,  # type: ignore[arg-type]
            StubEmbedder(),
            config=RetrieveConfig(k_before=3, k_after=2, score_threshold=0.99),
        )
        result = tight.retrieve("общий вопрос без совпадений", mode="vector_filter")
        self.assertEqual(result.hits, [])
        self.assertGreater(result.dropped, 0)

    def test_hybrid_surfaces_lexical_identifier(self) -> None:
        result = self.retriever.retrieve("функция is_search_empty в pipeline.py", mode="hybrid")
        ids = [hit.chunk_id for hit in result.hits]
        self.assertIn("c-empty", ids)

    def test_rewrite_mode_searches_rewritten_query(self) -> None:
        result = self.retriever.retrieve(
            "Какая функция считает поиск пустым?",
            rewritten_query="is_search_empty",
            mode="rewrite",
        )
        self.assertEqual(result.search_query, "is_search_empty")
        self.assertEqual(self.index.queries[-1][0], "is_search_empty")

    def test_full_mode_uses_original_and_rewritten_queries(self) -> None:
        result = self.retriever.retrieve(
            "Какая функция считает поиск пустым?",
            rewritten_query="is_search_empty",
            mode="full",
        )
        self.assertIn("is_search_empty", result.search_query)
        self.assertIn("Какая функция считает поиск пустым?", result.search_query)
        queries = [item[0] for item in self.index.queries]
        self.assertIn("Какая функция считает поиск пустым?", queries)
        self.assertIn("is_search_empty", queries)
        ids = [hit.chunk_id for hit in result.hits]
        self.assertIn("c-empty", ids)

    def test_full_mode_still_finds_token_dropped_by_rewrite(self) -> None:
        result = self.retriever.retrieve(
            "Какая функция is_search_empty считает поиск пустым?",
            rewritten_query="пустой результат поиска payload",
            mode="full",
        )
        ids = [hit.chunk_id for hit in result.hits]
        self.assertIn("c-empty", ids)


class AgentModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.index = sample_index()
        self.retriever = Retriever(
            self.index,  # type: ignore[arg-type]
            StubEmbedder(),
            config=RetrieveConfig(index_name="structural", k_before=3, k_after=2, score_threshold=0.45, lexical_k=3),
        )
        self.chat = StubChat(["ответ модели"])
        self.agent = RagAgent(self.chat, retriever=self.retriever, strategy="structural", mode="vector")

    def test_vector_ask_sends_context(self) -> None:
        result = self.agent.ask("Какой код в брифе?", mode="vector")
        self.assertEqual(result["mode"], "vector")
        self.assertEqual(result["answer"], "ответ модели")
        self.assertTrue(result["hits"])
        self.assertIn("ORCH-20-BRIEF", self.chat.calls[0][1]["content"])

    def test_empty_filter_sends_empty_context_honestly(self) -> None:
        tight = Retriever(
            self.index,  # type: ignore[arg-type]
            StubEmbedder(),
            config=RetrieveConfig(index_name="structural", score_threshold=0.99, k_before=3, k_after=2),
        )
        agent = RagAgent(self.chat, retriever=tight, mode="vector_filter")
        result = agent.ask("ничего не найдётся", mode="vector_filter")
        self.assertEqual(result["hits"], [])
        self.assertIn("(чанков нет)", result["messages"][1]["content"])
        self.assertEqual(len(self.chat.calls), 1)

    def test_rewrite_is_one_chat_call_then_search(self) -> None:
        self.chat.answers = ["is_search_empty empty hits", "ответ"]
        result = self.agent.ask("Какая функция считает поиск пустым?", mode="rewrite")
        self.assertEqual(result["rewritten_query"], "is_search_empty empty hits")
        self.assertEqual(result["search_query"], "is_search_empty empty hits")
        self.assertEqual(len(self.chat.calls), 2)
        self.assertIn("поисковый запрос", self.chat.calls[0][0]["content"].lower())
        self.assertIn("is_search_empty", self.index.queries[-1][0])

    def test_precomputed_rewrite_is_not_called_again(self) -> None:
        result = self.agent.ask(
            "Какая функция считает поиск пустым?",
            mode="rewrite",
            rewritten_query="is_search_empty",
        )
        self.assertEqual(result["rewritten_query"], "is_search_empty")
        self.assertEqual(len(self.chat.calls), 1)
        self.assertEqual(self.index.queries[-1][0], "is_search_empty")

    def test_retrieve_only_skips_generation(self) -> None:
        result = self.agent.ask("Какой код в брифе?", mode="vector", retrieve_only=True)
        self.assertEqual(result["answer"], "")
        self.assertEqual(self.chat.calls, [])
        self.assertTrue(result["hits"])

    def test_k_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            RagAgent(StubChat(), k=0)

    def test_default_k_matches_settings(self) -> None:
        agent = RagAgent(StubChat(), retriever=self.retriever)
        self.assertEqual(agent.k, TOP_K_AFTER)
        self.assertEqual(TOP_K_BEFORE, 20)

    def test_payload_for_print_drops_secrets(self) -> None:
        payload = payload_for_print(
            {"model": "deepseek-flash", "api_key": "SECRET", "Authorization": "Bearer SECRET"}
        )
        self.assertNotIn("api_key", payload)
        self.assertNotIn("Authorization", payload)
        self.assertEqual(payload["model"], "deepseek-flash")


class ChatClientSafetyTests(unittest.TestCase):
    def test_chat_client_stores_payload_without_header(self) -> None:
        client = ChatClient("secret-key", "deepseek-flash")
        self.assertEqual(client.api_key, "secret-key")
        self.assertIsNone(client.last_payload)


if __name__ == "__main__":
    unittest.main()
