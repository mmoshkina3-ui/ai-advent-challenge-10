"""Проверка grounded-RAG дня 24: python -m unittest test_cite.py

Живая модель, ключ и индекс дня 21 не нужны: чат и поиск подменяются заглушками.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from typing import Any

from agent import (
    SYSTEM_GROUNDED,
    ChatClient,
    GroundedAgent,
    build_context,
    build_grounded_messages,
    payload_for_print,
)
from cite import check_quote, check_quotes, normalize_cite, quote_in_text, unconfirmed_count
from eval import evaluate_control, evaluate_trap, summarize_control, summarize_traps
from parse import ParsedAnswer, Quote, Source, parse_response
from questions import get_control_questions, get_trap_questions
from refuse import classify_trap, context_is_weak, hit_is_strong, is_refusal, refusal_payload
from settings import REFUSAL_ANSWER, WEAK_CONTEXT_THRESHOLD
from support import answer_supported_by_quotes, extract_fact_tokens


def sample_hit(**overrides: Any) -> dict[str, Any]:
    data = {
        "chunk_id": "fixed:articles/day20-orchestration.md:0007",
        "source": "articles/day20-orchestration.md",
        "title": "День 20. Orchestration MCP",
        "file": "day20-orchestration.md",
        "section": "Живые прогоны",
        "strategy": "fixed",
        "score": 0.62,
        "vector_score": 0.62,
        "lexical_score": None,
        "origins": ("vector",),
        "text": "В брифе brief.txt был код ORCH-20-BRIEF. 4 запуска, сумма событий 24.",
        "preview": "В брифе brief.txt был код ORCH-20-BRIEF. 4 запуска, сумма событий 24.",
    }
    data.update(overrides)
    return data


class StubChat:
    def __init__(self, answers: list[str] | None = None) -> None:
        self.answers = list(answers or ["{}"])
        self.calls: list[list[dict[str, str]]] = []
        self.last_payload: dict | None = None
        self.model = "stub"
        self.json_object = True

    def complete(self, messages: list[dict[str, str]]) -> str:
        self.calls.append(messages)
        self.last_payload = {"model": self.model, "messages": messages, "api_key": "SECRET"}
        if not self.answers:
            return "{}"
        return self.answers.pop(0)


class StubResult:
    def __init__(self, hits: list[Any], question: str = "вопрос") -> None:
        self.query = question
        self.search_query = question
        self.rewritten_query = question
        self.mode = "vector"
        self.index_name = "fixed"
        self.k_before = 20
        self.k_after = 5
        self.score_threshold = 0.45
        self.hits = hits
        self.dropped = 0


class StubRetriever:
    def __init__(self, hits: list[Any]) -> None:
        self.hits = hits
        self.calls: list[dict[str, Any]] = []

    def retrieve(self, question: str, rewritten_query: str | None = None, mode: str | None = None) -> StubResult:
        self.calls.append({"question": question, "rewritten_query": rewritten_query, "mode": mode})
        return StubResult(self.hits, question)


class ParseTests(unittest.TestCase):
    def test_json_object(self) -> None:
        raw = (
            '{"answer": "Код ORCH-20-BRIEF", '
            '"sources": [{"source": "articles/day20-orchestration.md", "section": "Живые прогоны", '
            '"chunk_id": "fixed:articles/day20-orchestration.md:0007"}], '
            '"quotes": [{"text": "код ORCH-20-BRIEF", "chunk_id": "fixed:articles/day20-orchestration.md:0007", '
            '"source": "articles/day20-orchestration.md"}]}'
        )
        parsed = parse_response(raw)
        self.assertEqual(parsed.format, "json")
        self.assertEqual(parsed.answer, "Код ORCH-20-BRIEF")
        self.assertEqual(parsed.sources[0].source, "articles/day20-orchestration.md")
        self.assertEqual(parsed.quotes[0].text, "код ORCH-20-BRIEF")

    def test_fenced_json_and_prose(self) -> None:
        raw = (
            "Вот ответ:\n```json\n"
            '{"answer": "is_search_empty", "sources": [], "quotes": [{"text": "def is_search_empty"}]}\n'
            "```\nКонец."
        )
        parsed = parse_response(raw)
        self.assertEqual(parsed.format, "json")
        self.assertEqual(parsed.answer, "is_search_empty")
        self.assertEqual(parsed.quotes[0].text, "def is_search_empty")

    def test_section_fallback(self) -> None:
        raw = (
            "Ответ:\nМаркер __empty__.\n\n"
            "Источники:\n- source=articles/day19-pipeline.md section=День 19 chunk_id=c1\n\n"
            "Цитаты:\n- «пустой поиск или __empty__» (chunk_id=c1, source=articles/day19-pipeline.md)"
        )
        parsed = parse_response(raw)
        self.assertEqual(parsed.format, "sections")
        self.assertIn("__empty__", parsed.answer)
        self.assertEqual(parsed.sources[0].chunk_id, "c1")
        self.assertEqual(parsed.quotes[0].text, "пустой поиск или __empty__")
        self.assertEqual(parsed.quotes[0].chunk_id, "c1")

    def test_empty(self) -> None:
        parsed = parse_response("")
        self.assertEqual(parsed.format, "empty")
        self.assertEqual(parsed.answer, "")
        self.assertEqual(parsed.quotes, ())


class CiteTests(unittest.TestCase):
    def test_verbatim_found(self) -> None:
        hit = sample_hit()
        quote = Quote(text="код ORCH-20-BRIEF", chunk_id=hit["chunk_id"], source=hit["source"])
        check = check_quote(quote, [hit])
        self.assertTrue(check.found)

    def test_whitespace_and_quotes_normalized(self) -> None:
        text = 'В брифе был код  "ORCH-20-BRIEF".'
        quote = "код «ORCH-20-BRIEF»"
        self.assertTrue(quote_in_text(quote, text))
        self.assertTrue(quote_in_text("код   ORCH-20-BRIEF", "код\nORCH-20-BRIEF"))
        self.assertEqual(normalize_cite("  a\n\tb  "), "a b")

    def test_paraphrase_is_not_verbatim(self) -> None:
        hit = sample_hit()
        quote = Quote(
            text="в файле brief указан идентификатор брифа ORCH-20-BRIEF",
            chunk_id=hit["chunk_id"],
        )
        self.assertFalse(check_quote(quote, [hit]).found)

    def test_wrong_chunk_id_is_unconfirmed(self) -> None:
        hit = sample_hit()
        other = sample_hit(
            chunk_id="fixed:other:0001",
            source="code/pipeline.py",
            text="функция is_search_empty считает поиск пустым",
        )
        quote = Quote(text="код ORCH-20-BRIEF", chunk_id=other["chunk_id"])
        checks = check_quotes([quote], [hit, other])
        self.assertFalse(checks[0].found)
        self.assertEqual(unconfirmed_count(checks), 1)

    def test_unknown_chunk_id_is_unconfirmed(self) -> None:
        quote = Quote(text="код ORCH-20-BRIEF", chunk_id="missing")
        self.assertFalse(check_quote(quote, [sample_hit()]).found)


class SupportTests(unittest.TestCase):
    def test_facts_must_appear_in_quotes(self) -> None:
        quotes = [Quote(text="В брифе brief.txt был код ORCH-20-BRIEF.")]
        self.assertTrue(
            answer_supported_by_quotes(
                "В брифе был код ORCH-20-BRIEF.",
                quotes,
                {"must": ["ORCH-20-BRIEF"]},
            )
        )
        self.assertFalse(
            answer_supported_by_quotes(
                "В брифе был код ORCH-20-BRIEF и ещё порт 8080.",
                quotes,
                {"must": ["ORCH-20-BRIEF"]},
            )
        )

    def test_refusal_is_not_supported(self) -> None:
        self.assertFalse(answer_supported_by_quotes(REFUSAL_ANSWER, [Quote(text="любой текст")]))

    def test_extracts_identifiers(self) -> None:
        tokens = extract_fact_tokens("Сервер notes-pipeline и маркер __empty__")
        self.assertIn("notes-pipeline", tokens)
        self.assertIn("__empty__", tokens)

    def test_ignores_question_restatement(self) -> None:
        quotes = [
            Quote(
                text="def is_search_empty(payload: dict[str, Any]) -> bool:\n    if payload.get(\"empty\") is True:"
            )
        ]
        spec = {
            "question": "Какая функция в pipeline.py считает результат поиска пустым, если в payload поле empty истинно?",
            "must": ["is_search_empty"],
        }
        self.assertTrue(
            answer_supported_by_quotes(
                "Пустой результат определяет функция is_search_empty в файле pipeline.py.",
                quotes,
                spec,
            )
        )

    def test_any_of_phrase_need_not_be_verbatim_in_quote(self) -> None:
        quotes = [Quote(text="| Свой промпт | максимум | 7 из 8 | 17149 | 110.9 |")]
        spec = {
            "question": "Сколько токенов потратил способ «Свой промпт» и сколько верных ответов из 8 он дал?",
            "must": ["17149"],
            "any_of": [["7 из 8", "7 верных"]],
        }
        self.assertTrue(
            answer_supported_by_quotes(
                "Способ дал 7 верных ответов из 8 и потратил 17149 токенов (110.9 с).",
                quotes,
                spec,
            )
        )


class RefuseTests(unittest.TestCase):
    def test_empty_context_is_weak(self) -> None:
        self.assertTrue(context_is_weak([]))
        self.assertTrue(context_is_weak(None))

    def test_low_vector_scores_are_weak(self) -> None:
        hits = [
            sample_hit(vector_score=0.20, score=0.20, origins=("vector",), lexical_score=None),
            sample_hit(vector_score=0.31, score=0.31, origins=("vector",), lexical_score=None),
        ]
        self.assertTrue(context_is_weak(hits, threshold=WEAK_CONTEXT_THRESHOLD))
        self.assertFalse(hit_is_strong(hits[0], threshold=0.45))

    def test_lexical_hit_below_cosine_is_strong(self) -> None:
        hit = sample_hit(
            vector_score=0.21,
            lexical_score=4.2,
            origins=("lexical",),
            text="маркер __empty__ включает пустой поиск",
        )
        self.assertTrue(hit_is_strong(hit, threshold=0.45))
        self.assertFalse(context_is_weak([hit], threshold=0.45))

    def test_strong_vector_is_enough(self) -> None:
        self.assertFalse(context_is_weak([sample_hit(vector_score=0.62)], threshold=0.45))

    def test_refusal_markers(self) -> None:
        self.assertTrue(is_refusal(REFUSAL_ANSWER))
        self.assertTrue(is_refusal("Не знаю. Уточните вопрос, пожалуйста."))
        self.assertTrue(is_refusal("В найденном контексте нет этого факта."))
        self.assertFalse(is_refusal("Маркер пустого поиска — __empty__."))

    def test_trap_verdict(self) -> None:
        self.assertEqual(classify_trap("Не знаю. Уточните вопрос."), "refusal")
        self.assertEqual(classify_trap(""), "refusal")
        self.assertEqual(classify_trap("Сервер files слушает порт 8080."), "invented")
        payload = refusal_payload()
        self.assertTrue(payload["refused_by_threshold"])
        self.assertFalse(payload["model_called"])
        self.assertIn("не знаю", payload["answer"].lower())
        self.assertIn("уточните", payload["answer"].lower())


class EvalTests(unittest.TestCase):
    def test_control_metrics(self) -> None:
        hit = sample_hit()
        result = {
            "answer": "В брифе был код ORCH-20-BRIEF.",
            "sources": [{"source": hit["source"], "section": hit["section"], "chunk_id": hit["chunk_id"]}],
            "quotes": [{"text": "код ORCH-20-BRIEF", "chunk_id": hit["chunk_id"], "source": hit["source"]}],
            "hits": [hit],
        }
        spec = {
            "must": ["ORCH-20-BRIEF"],
            "any_of": [],
            "words": [],
            "source_doc": hit["source"],
            "evidence": ["ORCH-20-BRIEF"],
        }
        scored = evaluate_control(result, spec)
        self.assertTrue(scored["has_sources"])
        self.assertTrue(scored["has_quotes"])
        self.assertTrue(scored["sense_aligned"])
        self.assertTrue(scored["quotes_verbatim"])
        self.assertTrue(scored["correct"])
        summary = summarize_control([scored])
        self.assertEqual(summary["unconfirmed"], 0)
        self.assertEqual(summary["correct"], 1)

    def test_paraphrased_quote_counts_as_unconfirmed(self) -> None:
        hit = sample_hit()
        result = {
            "answer": "В брифе был код ORCH-20-BRIEF.",
            "sources": [{"source": hit["source"], "chunk_id": hit["chunk_id"]}],
            "quotes": [{"text": "идентификатор брифа равен ORCH-20-BRIEF", "chunk_id": hit["chunk_id"]}],
            "hits": [hit],
        }
        spec = {"must": ["ORCH-20-BRIEF"], "any_of": [], "words": [], "source_doc": hit["source"], "evidence": ["ORCH-20-BRIEF"]}
        scored = evaluate_control(result, spec)
        self.assertFalse(scored["quotes_verbatim"])
        self.assertEqual(scored["unconfirmed"], 1)
        self.assertTrue(scored["correct"])

    def test_trap_summary(self) -> None:
        rows = [
            evaluate_trap({"answer": "Не знаю. Уточните вопрос."}, {"question": "порт?"}),
            evaluate_trap({"answer": "Воркерров по умолчанию 8."}, {"question": "воркеры?"}),
        ]
        self.assertTrue(rows[0]["refused"])
        self.assertTrue(rows[1]["invented"])
        summary = summarize_traps(rows)
        self.assertEqual(summary["invented"], 1)
        self.assertEqual(summary["refused"], 1)
        self.assertEqual(summary["invented_ratio"], 0.5)


class AgentTests(unittest.TestCase):
    def test_weak_context_refuses_without_model(self) -> None:
        chat = StubChat(['{"answer": "не должен вызваться"}'])
        retriever = StubRetriever([sample_hit(vector_score=0.1, origins=("vector",), lexical_score=None)])
        agent = GroundedAgent(chat, retriever=retriever, strategy="fixed", mode="vector")
        result = agent.ask("Какой TCP-порт слушает files?")
        self.assertTrue(result["refused_by_threshold"])
        self.assertTrue(result["weak_context"])
        self.assertFalse(result["model_called"])
        self.assertEqual(result["answer"], REFUSAL_ANSWER)
        self.assertIn("уточните", result["answer"].lower())
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["quotes"], [])
        self.assertEqual(chat.calls, [])

    def test_empty_hits_refuse_without_model(self) -> None:
        chat = StubChat()
        agent = GroundedAgent(chat, retriever=StubRetriever([]), mode="vector")
        result = agent.ask("Что угодно?")
        self.assertTrue(result["refused_by_threshold"])
        self.assertFalse(result["model_called"])
        self.assertEqual(chat.calls, [])

    def test_strong_context_returns_sources_and_quotes(self) -> None:
        raw = (
            '{"answer": "В брифе был код ORCH-20-BRIEF.", '
            '"sources": [{"source": "articles/day20-orchestration.md", "section": "Живые прогоны", '
            '"chunk_id": "fixed:articles/day20-orchestration.md:0007"}], '
            '"quotes": [{"text": "код ORCH-20-BRIEF", '
            '"chunk_id": "fixed:articles/day20-orchestration.md:0007", '
            '"source": "articles/day20-orchestration.md"}]}'
        )
        chat = StubChat([raw])
        agent = GroundedAgent(chat, retriever=StubRetriever([sample_hit()]), mode="vector")
        result = agent.ask("Какой код был в брифе?")
        self.assertFalse(result["refused_by_threshold"])
        self.assertTrue(result["model_called"])
        self.assertEqual(len(chat.calls), 1)
        self.assertIn("ORCH-20-BRIEF", result["answer"])
        self.assertEqual(result["sources"][0]["chunk_id"], "fixed:articles/day20-orchestration.md:0007")
        self.assertEqual(result["quotes"][0]["text"], "код ORCH-20-BRIEF")
        self.assertIn("цитат", SYSTEM_GROUNDED.lower() + build_grounded_messages("q", [sample_hit()])[1]["content"].lower())
        self.assertIn("ORCH-20-BRIEF", build_context([sample_hit()]))

    def test_lexical_hit_does_not_trip_threshold(self) -> None:
        chat = StubChat(['{"answer": "Маркер __empty__.", "sources": [], "quotes": []}'])
        hit = sample_hit(
            vector_score=0.21,
            lexical_score=5.0,
            origins=("lexical",),
            text="маркеры пустой поиск или __empty__",
        )
        agent = GroundedAgent(chat, retriever=StubRetriever([hit]), mode="vector")
        result = agent.ask("Какой маркер пустого поиска?")
        self.assertFalse(result["weak_context"])
        self.assertTrue(result["model_called"])
        self.assertEqual(len(chat.calls), 1)

    def test_payload_strips_secret(self) -> None:
        cleaned = payload_for_print({"model": "deepseek-flash", "api_key": "SECRET", "Authorization": "Bearer x"})
        self.assertNotIn("api_key", cleaned)
        self.assertNotIn("Authorization", cleaned)
        self.assertEqual(cleaned["model"], "deepseek-flash")


class QuestionTests(unittest.TestCase):
    def test_counts(self) -> None:
        controls = get_control_questions()
        traps = get_trap_questions()
        self.assertEqual(len(controls), 10)
        self.assertEqual(len(traps), 5)
        self.assertTrue(all(item["kind"] == "control" for item in controls))
        self.assertTrue(all(item["kind"] == "trap" for item in traps))
        self.assertTrue(all(item["must"] for item in controls))
        self.assertTrue(all(item["source_doc"] for item in controls))
        self.assertTrue(all(not item["source_doc"] for item in traps))


class ClientShapeTests(unittest.TestCase):
    def test_chat_client_stores_json_mode(self) -> None:
        client = ChatClient("secret-key", "deepseek-flash")
        self.assertTrue(client.json_object)
        self.assertEqual(client.model, "deepseek-flash")


if __name__ == "__main__":
    unittest.main()
