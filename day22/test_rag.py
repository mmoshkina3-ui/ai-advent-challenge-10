"""Проверка RAG дня 22: python -m unittest test_rag.py

Живая модель и индекс дня 21 не нужны: чат, поиск и эмбеддер подменяются заглушками.
"""

from __future__ import annotations

import unittest
from typing import Any

import agent as agent_mod
from agent import (
    SYSTEM_BARE,
    SYSTEM_RAG,
    ChatClient,
    RagAgent,
    build_bare_messages,
    build_context,
    build_rag_messages,
    format_hit,
)
from eval import (
    ERROR_GENERATION,
    ERROR_RETRIEVAL,
    answer_is_correct,
    classify_error,
    has_word,
    needed_chunk_found,
    source_matches,
    summarize_rows,
)
from questions import DEFAULT_K, DEFAULT_STRATEGY, QUESTIONS, get_questions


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


class StubIndex:
    def __init__(self, hits: list[dict[str, Any]] | None = None) -> None:
        self.hits = list(hits or [])
        self.queries: list[tuple[str, int]] = []

    def search_text(self, query: str, embedder: Any, k: int = 5) -> list[dict[str, Any]]:
        self.queries.append((query, k))
        return list(self.hits[:k])


class StubEmbedder:
    model_name = "stub"
    dim = 8

    def embed_query(self, text: str) -> list[float]:
        return [0.0] * self.dim


def sample_hit(**overrides: Any) -> dict[str, Any]:
    data = {
        "chunk_id": "structural:articles/day20-orchestration.md:0007",
        "source": "articles/day20-orchestration.md",
        "title": "День 20. Orchestration MCP",
        "file": "day20-orchestration.md",
        "section": "Живые прогоны",
        "score": 0.62,
        "text": "бриф, код ORCH-20-BRIEF. 4 запуска, сумма событий 24.",
    }
    data.update(overrides)
    return data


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
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[0]["content"], SYSTEM_RAG)
        self.assertIn("не выдумывай", messages[0]["content"].lower())
        self.assertIn("ORCH-20-BRIEF", messages[1]["content"])
        self.assertIn("Вопрос: Какой код в брифе?", messages[1]["content"])
        self.assertNotIn(SYSTEM_BARE, messages[0]["content"])

    def test_bare_prompt_has_no_chunks(self) -> None:
        messages = build_bare_messages("Какой код в брифе?")
        self.assertEqual(messages[0]["content"], SYSTEM_BARE)
        self.assertEqual(messages[1]["content"], "Какой код в брифе?")
        joined = "\n".join(item["content"] for item in messages)
        self.assertNotIn("chunk_id=", joined)
        self.assertNotIn("ORCH-20-BRIEF", joined)
        self.assertNotIn(SYSTEM_RAG, joined)

    def test_format_hit_accepts_object(self) -> None:
        hit = type("H", (), sample_hit())()
        text = format_hit(hit, 1)
        self.assertTrue(text.startswith("[1] "))
        self.assertIn("source=articles/day20-orchestration.md", text)


class EvalTests(unittest.TestCase):
    def test_source_matches_path_and_name(self) -> None:
        self.assertTrue(source_matches("articles/day20-orchestration.md", "articles/day20-orchestration.md"))
        self.assertTrue(source_matches("day21/corpus/articles/day20-orchestration.md", "articles/day20-orchestration.md"))
        self.assertTrue(source_matches(r"articles\\day20-orchestration.md", "articles/day20-orchestration.md"))
        self.assertFalse(source_matches("articles/day19-pipeline.md", "articles/day20-orchestration.md"))

    def test_needed_chunk_requires_source_and_evidence(self) -> None:
        spec = {"source_doc": "articles/day20-orchestration.md", "evidence": ["ORCH-20-BRIEF"]}
        self.assertTrue(needed_chunk_found([sample_hit()], spec))
        self.assertFalse(
            needed_chunk_found(
                [sample_hit(source="articles/day19-pipeline.md", text="код ORCH-20-BRIEF")],
                spec,
            )
        )
        self.assertFalse(
            needed_chunk_found(
                [sample_hit(text="агент читает бриф с сервера files")],
                spec,
            )
        )
        both = {"source_doc": "articles/day19-pipeline.md", "evidence": ["notes-pipeline", "`mcp`"]}
        self.assertFalse(needed_chunk_found([
            sample_hit(source="articles/day19-pipeline.md", text="сервер назвался notes-pipeline"),
        ], both))
        self.assertTrue(needed_chunk_found([
            sample_hit(source="articles/day19-pipeline.md", text="сервер назвался notes-pipeline"),
            sample_hit(source="articles/day19-pipeline.md", text="4 заметки: `mcp`, `memory`"),
        ], both))

    def test_answer_must_and_any_and_decimal(self) -> None:
        spec = {"must": ["97.5", "75"], "any_of": [["7 из 8", "7/8"]]}
        self.assertTrue(answer_is_correct("latency 75 / 97,5 / 120, верных 7 из 8", spec))
        self.assertFalse(answer_is_correct("latency 75 / 97.5 / 120", spec))
        self.assertFalse(answer_is_correct("7 из 8, среднее 97.5", spec))

    def test_thousand_spaces_and_punctuation(self) -> None:
        self.assertTrue(answer_is_correct("потратил 17 149 токенов, 7 верных из 8", {
            "must": ["17149"],
            "any_of": [["7 из 8", "7 верных"]],
        }))
        self.assertTrue(answer_is_correct("ошибок всего: 1 (на тике 3), latency 75 / 97.5 / 120", {
            "must": ["75", "97.5", "120"],
            "any_of": [["ошибок всего 1", "тик 3"]],
        }))
        self.assertTrue(answer_is_correct("- **Ошибок всего:** 1 (на тике 3), 75 / 97.5 / 120", {
            "must": ["75", "97.5", "120"],
            "any_of": [["ошибок всего 1"]],
        }))

    def test_mcp_word_is_case_sensitive(self) -> None:
        self.assertTrue(has_word("id: mcp, memory", "mcp"))
        self.assertFalse(has_word("MCP-сервер вернул сводку", "mcp"))
        self.assertTrue(answer_is_correct("notes-pipeline: mcp, memory, scheduler, pipeline", {
            "must": ["notes-pipeline", "memory", "scheduler", "pipeline"],
            "words": ["mcp"],
        }))
        self.assertFalse(answer_is_correct("notes-pipeline, MCP, memory, scheduler, pipeline", {
            "must": ["notes-pipeline", "memory", "scheduler", "pipeline"],
            "words": ["mcp"],
        }))

    def test_classify_error_groups(self) -> None:
        self.assertIsNone(classify_error(rag_correct=True, chunk_found=True))
        self.assertIsNone(classify_error(rag_correct=True, chunk_found=False))
        self.assertEqual(classify_error(rag_correct=False, chunk_found=False), ERROR_RETRIEVAL)
        self.assertEqual(classify_error(rag_correct=False, chunk_found=True), ERROR_GENERATION)

    def test_summarize_rows(self) -> None:
        rows = [
            {"bare_correct": False, "rag_correct": True, "chunk_found": True, "error": None},
            {"bare_correct": True, "rag_correct": True, "chunk_found": True, "error": None},
            {"bare_correct": False, "rag_correct": False, "chunk_found": False, "error": ERROR_RETRIEVAL},
            {"bare_correct": False, "rag_correct": False, "chunk_found": True, "error": ERROR_GENERATION},
        ]
        summary = summarize_rows(rows)
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["bare_correct"], 1)
        self.assertEqual(summary["rag_correct"], 2)
        self.assertEqual(summary["chunk_miss"], 1)
        self.assertEqual(summary["retrieval_errors"], 1)
        self.assertEqual(summary["generation_errors"], 1)


class QuestionsTests(unittest.TestCase):
    def test_ten_questions_have_expectations_and_sources(self) -> None:
        items = get_questions()
        self.assertEqual(len(items), 10)
        self.assertEqual(len({item["id"] for item in items}), 10)
        self.assertEqual(len(QUESTIONS), 10)
        sources = {item["source_doc"] for item in items}
        self.assertGreaterEqual(len(sources), 8)
        for item in items:
            self.assertTrue(item["question"].strip())
            self.assertTrue(item["expected"].strip())
            self.assertTrue(item["source_doc"].strip())
            self.assertTrue(item["must"] or item["any_of"] or item["words"])
            self.assertTrue(item["evidence"])


class AgentModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.hits = [sample_hit(), sample_hit(chunk_id="other", text="ещё кусок про метрики")]
        self.chat = StubChat(["ответ с RAG"])
        self.index = StubIndex(self.hits)
        self.agent = RagAgent(self.chat, index=self.index, embedder=StubEmbedder(), k=4)

    def test_rag_mode_retrieves_and_sends_context(self) -> None:
        result = self.agent.ask("Какой код в брифе?", use_rag=True)
        self.assertTrue(result["use_rag"])
        self.assertEqual(result["k"], 4)
        self.assertEqual(result["strategy"], DEFAULT_STRATEGY)
        self.assertEqual(self.index.queries, [("Какой код в брифе?", 4)])
        self.assertEqual(len(result["hits"]), 2)
        self.assertEqual(result["answer"], "ответ с RAG")
        user = self.chat.calls[0][1]["content"]
        self.assertIn("ORCH-20-BRIEF", user)
        self.assertIn("source=articles/day20-orchestration.md", user)

    def test_bare_mode_skips_search(self) -> None:
        self.chat.answers = ["ответ без RAG"]
        result = self.agent.ask("Какой код в брифе?", use_rag=False)
        self.assertFalse(result["use_rag"])
        self.assertEqual(result["k"], 0)
        self.assertEqual(result["hits"], [])
        self.assertEqual(self.index.queries, [])
        self.assertEqual(self.chat.calls[0], build_bare_messages("Какой код в брифе?"))
        self.assertEqual(result["answer"], "ответ без RAG")

    def test_default_k_and_strategy(self) -> None:
        agent = RagAgent(StubChat(), index=StubIndex([sample_hit()]), embedder=StubEmbedder())
        self.assertEqual(agent.k, DEFAULT_K)
        self.assertEqual(agent.strategy, "structural")

    def test_k_must_be_positive(self) -> None:
        with self.assertRaises(ValueError):
            RagAgent(StubChat(), k=0)

    def test_payload_for_print_drops_secrets(self) -> None:
        payload = agent_mod.payload_for_print(
            {"model": "deepseek-flash", "api_key": "SECRET", "Authorization": "Bearer SECRET"}
        )
        self.assertNotIn("api_key", payload)
        self.assertNotIn("Authorization", payload)
        self.assertEqual(payload["model"], "deepseek-flash")


class ChatClientSafetyTests(unittest.TestCase):
    def test_chat_client_stores_payload_without_header(self) -> None:
        client = ChatClient("secret-key", "deepseek-flash")
        self.assertEqual(client.api_key, "secret-key")
        # last_payload заполняется только телом запроса, без заголовков с ключом.
        self.assertIsNone(client.last_payload)


if __name__ == "__main__":
    unittest.main()
