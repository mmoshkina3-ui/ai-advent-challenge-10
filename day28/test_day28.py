"""Проверки дня 28 без сети и без живой модели.

Запуск из каталога day28: python -m unittest test_day28.py
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent import LocalAgent
from context import (
    compress_with_model,
    keep_verbatim_spans,
    pack_context,
    pack_facts,
    pack_full,
    pack_sliding,
    pack_summary,
)
from ollama import Generation, LocalChat, model_present, ollama_reachable
from report import pending_runs, render
from schema import context_fit, validate_answer
from score import context_loss, evaluate_control, evaluate_trap, questions
from settings import WEAK_CONTEXT_THRESHOLD


def sample_hit(**overrides):
    data = {
        "chunk_id": "fixed:articles/day20-orchestration.md:0007",
        "source": "articles/day20-orchestration.md",
        "title": "День 20",
        "section": "Живые прогоны",
        "text": "В брифе brief.txt был код ORCH-20-BRIEF. 4 запуска, сумма событий 24.",
        "score": 0.7,
        "vector_score": 0.7,
        "origins": ["vector"],
    }
    data.update(overrides)
    return data


def good_json(hit: dict | None = None) -> str:
    row = hit or sample_hit()
    payload = {
        "answer": "В брифе был код ORCH-20-BRIEF.",
        "unknown": False,
        "sources": [
            {
                "source": row["source"],
                "section": row["section"],
                "chunk_id": row["chunk_id"],
            }
        ],
        "quotes": [
            {
                "text": "код ORCH-20-BRIEF",
                "chunk_id": row["chunk_id"],
                "source": row["source"],
            }
        ],
    }
    return json.dumps(payload, ensure_ascii=False)


class StubChat:
    def __init__(self, answers: list[str], backend: str = "ollama", prompt_tokens: int = 120) -> None:
        self.answers = list(answers)
        self.calls: list[dict] = []
        self.model = "qwen2.5:3b"
        self.backend = backend
        self.num_ctx = 2048
        self.prompt_tokens = prompt_tokens

    def complete(self, messages, *, schema=None, json_mode=True) -> Generation:
        self.calls.append({"messages": messages, "schema": schema, "json_mode": json_mode})
        content = self.answers.pop(0) if self.answers else "{}"
        return Generation(
            content=content,
            prompt_eval_count=self.prompt_tokens,
            eval_count=30,
            latency_sec=0.2,
            model=self.model,
            backend=self.backend,
            num_ctx=self.num_ctx,
            format_mode="schema" if schema else "json",
        )


class StubRetriever:
    def __init__(self, hits: list[dict]) -> None:
        self.hits = hits
        self.calls: list[dict] = []

    def retrieve(self, question, rewritten_query=None, mode=None):
        self.calls.append(
            {"question": question, "rewritten_query": rewritten_query, "mode": mode}
        )
        return SimpleNamespace(
            hits=self.hits,
            search_query=rewritten_query or question,
            rewritten_query=rewritten_query,
            mode=mode or "full",
            index_name="fixed",
            dropped=0,
        )


class SchemaTests(unittest.TestCase):
    def test_accepts_verbatim_quote(self) -> None:
        hit = sample_hit()
        parsed, errors = validate_answer(good_json(hit), [hit])
        self.assertEqual(errors, [])
        self.assertFalse(parsed["unknown"])

    def test_rejects_missing_field_and_bad_quote(self) -> None:
        hit = sample_hit()
        _parsed, missing = validate_answer('{"answer": "x"}', [hit])
        self.assertTrue(any("unknown" in item for item in missing))
        raw = good_json(hit).replace("код ORCH-20-BRIEF", "совсем другой пересказ")
        _parsed, bad = validate_answer(raw, [hit])
        self.assertTrue(any("дословно" in item for item in bad))

    def test_rejects_unknown_chunk(self) -> None:
        hit = sample_hit()
        raw = good_json(hit).replace(hit["chunk_id"], "нет-такого")
        _parsed, errors = validate_answer(raw, [hit])
        self.assertTrue(any("нет среди найденных" in item for item in errors))

    def test_unknown_without_quotes_is_ok(self) -> None:
        raw = json.dumps(
            {"answer": "Не знаю. В фрагментах этого нет.", "unknown": True, "sources": [], "quotes": []},
            ensure_ascii=False,
        )
        _parsed, errors = validate_answer(raw, [sample_hit()])
        self.assertEqual(errors, [])

    def test_unknown_requires_refusal_phrase(self) -> None:
        raw = json.dumps(
            {"answer": "Порт 8080.", "unknown": True, "sources": [], "quotes": []},
            ensure_ascii=False,
        )
        _parsed, errors = validate_answer(raw, [sample_hit()])
        self.assertTrue(any("не знаю" in item for item in errors))

    def test_fit_compares_prompt_eval_count(self) -> None:
        self.assertEqual(context_fit(100, 2048), "fit")
        self.assertEqual(context_fit(2048, 2048), "overflow")
        self.assertEqual(context_fit(None, 2048), "unknown")


class ContextTests(unittest.TestCase):
    def test_sliding_keeps_top_k(self) -> None:
        hits = [
            sample_hit(chunk_id="c1", text="первый чанк ORCH-20-BRIEF"),
            sample_hit(chunk_id="c2", text="второй чанк"),
            sample_hit(chunk_id="c3", text="третий УНИКАЛЬНОЕ-СЛОВО-777"),
        ]
        packed = pack_sliding(hits, k=2)
        self.assertEqual(packed.chunk_ids, ["c1", "c2"])
        self.assertNotIn("УНИКАЛЬНОЕ-СЛОВО-777", packed.text)
        self.assertEqual(len(packed.hits), 3)

    def test_facts_keep_matching_sentence_and_original_quote(self) -> None:
        hits = [
            sample_hit(),
            sample_hit(
                chunk_id="c-weather",
                source="other.md",
                section="Погода",
                text="Завтра тёплая погода и ветер у моря.",
            ),
        ]
        packed = pack_facts(hits, "Какой код ORCH-20-BRIEF был в брифе?")
        self.assertIn("ORCH-20-BRIEF", packed.text)
        self.assertNotIn("тёплая погода", packed.text)
        self.assertIn("Завтра тёплая погода", packed.hits[1]["text"])
        quote = "код ORCH-20-BRIEF"
        self.assertIn(quote, packed.hits[0]["text"])

    def test_summary_is_shorter_and_verbatim(self) -> None:
        filler = "Лишняя строка про планировщик без нужного кода.\n" * 30
        hits = [sample_hit(text=filler + "В брифе был код ORCH-20-BRIEF.\n" + filler)]
        full = pack_full(hits)
        summary = pack_summary(hits, "код ORCH-20-BRIEF в брифе")
        self.assertLess(summary.char_count, full.char_count)
        self.assertIn("Памятка", summary.text)
        self.assertIn("ORCH-20-BRIEF", summary.text)

    def test_auto_shrinks_when_budget_is_tiny(self) -> None:
        hits = [sample_hit(text="абзац " * 400 + " ORCH-20-BRIEF")]
        wide = pack_context(hits, "ORCH-20-BRIEF", "auto", num_ctx=100000)
        narrow = pack_context(hits, "ORCH-20-BRIEF", "auto", num_ctx=32)
        self.assertEqual(wide.strategy, "full")
        self.assertNotEqual(narrow.strategy, "full")
        self.assertLessEqual(narrow.char_count, wide.char_count)

    def test_model_compress_drops_paraphrase(self) -> None:
        hit = sample_hit()

        def complete(_messages):
            return json.dumps(
                {"sentences": ["код ORCH-20-BRIEF", "автор придумал порт 9999"]},
                ensure_ascii=False,
            )

        packed = compress_with_model([hit], "код ORCH-20-BRIEF", complete)
        self.assertIn("ORCH-20-BRIEF", packed.text)
        self.assertNotIn("9999", packed.text)
        kept = keep_verbatim_spans(["код ORCH-20-BRIEF", "выдумка"], [hit])
        self.assertEqual(len(kept), 1)


class AgentTests(unittest.TestCase):
    def test_local_path_does_not_load_cloud(self) -> None:
        self.assertNotIn("cloud", sys.modules)

    def test_retry_then_accept(self) -> None:
        hit = sample_hit()
        chat = StubChat(["не json", good_json(hit)])
        agent = LocalAgent(chat, retriever=StubRetriever([hit]), max_attempts=3)
        result = agent.ask("Какой код был в брифе?")
        self.assertTrue(result["format_ok"])
        self.assertEqual(result["format_retries"], 1)
        self.assertEqual(result["format_attempts"], 2)
        self.assertEqual(result["fits_context"], "fit")
        self.assertEqual(chat.backend, "ollama")
        self.assertNotIn("deepseek", json.dumps(chat.calls))

    def test_retries_stop(self) -> None:
        hit = sample_hit()
        chat = StubChat(["мусор", "ещё мусор", good_json(hit)])
        agent = LocalAgent(chat, retriever=StubRetriever([hit]), max_attempts=2)
        result = agent.ask("вопрос")
        self.assertFalse(result["format_ok"])
        self.assertEqual(result["format_attempts"], 2)
        self.assertEqual(result["format_retries"], 1)
        self.assertEqual(len(chat.answers), 1)

    def test_rewrite_off_by_default_and_on_uses_same_client(self) -> None:
        hit = sample_hit()
        retriever = StubRetriever([hit])
        chat = StubChat([good_json(hit)])
        agent = LocalAgent(chat, retriever=retriever, rewrite=False)
        agent.ask("вопрос про ORCH-20-BRIEF")
        self.assertIsNone(retriever.calls[0]["rewritten_query"])
        self.assertEqual(len(chat.calls), 1)

        retriever = StubRetriever([hit])
        chat = StubChat(["ORCH-20-BRIEF бриф", good_json(hit)])
        agent = LocalAgent(chat, retriever=retriever, rewrite=True)
        agent.ask("Какой код ORCH-20-BRIEF?")
        self.assertIn("ORCH-20-BRIEF", retriever.calls[0]["rewritten_query"])
        self.assertIsNone(chat.calls[0]["schema"])
        self.assertEqual(chat.calls[0]["json_mode"], False)

    def test_foreign_backend_is_rejected(self) -> None:
        hit = sample_hit()
        chat = StubChat([good_json(hit)], backend="deepseek")
        agent = LocalAgent(chat, retriever=StubRetriever([hit]), expect_backend="ollama")
        with self.assertRaises(RuntimeError):
            agent.ask("вопрос")

    def test_day24_rules_and_trap_flag(self) -> None:
        controls, traps = questions()
        self.assertEqual(len(controls), 10)
        self.assertEqual(len(traps), 5)
        spec = next(item for item in controls if item["id"] == "q01-brief")
        hit = sample_hit()
        result = {
            "answer": "В брифе был код ORCH-20-BRIEF.",
            "sources": [{"source": hit["source"], "section": hit["section"], "chunk_id": hit["chunk_id"]}],
            "quotes": [{"text": "код ORCH-20-BRIEF", "chunk_id": hit["chunk_id"], "source": hit["source"]}],
            "hits": [hit],
            "unknown": False,
            "format_ok": True,
            "format_retries": 0,
            "format_attempts": 1,
            "fits_context": "fit",
            "prompt_eval_count": 80,
            "num_ctx": 2048,
            "latency_sec": 0.2,
            "model_called": True,
            "refused_by_threshold": False,
            "weak_context": False,
        }
        scored = evaluate_control(result, spec)
        self.assertTrue(scored["correct"])
        self.assertTrue(scored["quotes_verbatim"])
        trap = {
            "answer": "Не знаю. В найденных фрагментах этого нет.",
            "sources": [],
            "quotes": [],
            "hits": [hit],
            "unknown": True,
            "format_ok": True,
            "format_retries": 0,
            "format_attempts": 1,
            "fits_context": "fit",
            "latency_sec": 0.1,
            "model_called": True,
            "refused_by_threshold": False,
            "weak_context": False,
        }
        trap_score = evaluate_trap(trap, traps[0])
        self.assertTrue(trap_score["refused"])
        self.assertFalse(trap_score["invented"])
        self.assertTrue(trap_score["unknown"])
        invented = dict(trap)
        invented["answer"] = "Сервер слушает порт 65535."
        invented["unknown"] = False
        invented_score = evaluate_trap(invented, traps[0])
        self.assertTrue(invented_score["invented"])
        loss = context_loss(
            {"q01-brief": {"correct": True}, "q02-empty-marker": {"correct": True}},
            {"q01-brief": {"correct": False}, "q02-empty-marker": {"correct": True}},
        )
        self.assertEqual(loss["lost"], ["q01-brief"])
        self.assertEqual(loss["lost_count"], 1)

    def test_threshold_matches_day24(self) -> None:
        import bridge

        remote = bridge.load_core()["settings"].WEAK_CONTEXT_THRESHOLD
        self.assertEqual(remote, WEAK_CONTEXT_THRESHOLD)


class OllamaClientTests(unittest.TestCase):
    def test_schema_payload_and_fallback(self) -> None:
        calls = []

        class Transport:
            def post_json(self, path, payload, timeout):
                calls.append((path, payload, timeout))
                if len(calls) == 1:
                    return 400, {"error": "schema rejected"}
                return 200, {
                    "message": {"role": "assistant", "content": "{\"answer\": \"Не знаю.\"}"},
                    "prompt_eval_count": 40,
                    "eval_count": 5,
                    "done": True,
                    "done_reason": "stop",
                }

        chat = LocalChat("qwen2.5:3b", transport=Transport(), num_ctx=1024)
        generated = chat.complete([{"role": "user", "content": "вопрос"}])
        self.assertEqual(calls[0][0], "/api/chat")
        self.assertEqual(calls[0][1]["options"]["num_ctx"], 1024)
        self.assertEqual(calls[0][1]["format"]["type"], "object")
        self.assertEqual(calls[1][1]["format"], "json")
        self.assertNotIn("deepseek", json.dumps(calls))
        self.assertEqual(generated.prompt_eval_count, 40)
        self.assertEqual(generated.backend, "ollama")
        self.assertFalse(chat.schema_supported)

    def test_probe_helpers(self) -> None:
        class Transport:
            def version(self):
                return 200, {"version": "0.40.21"}

            def tags(self):
                return 200, {"models": [{"name": "qwen2.5:3b"}]}

        ok, version = ollama_reachable(Transport())
        self.assertTrue(ok)
        self.assertEqual(version, "0.40.21")
        present, names = model_present(Transport(), "qwen2.5:3b")
        self.assertTrue(present)
        self.assertEqual(names, ["qwen2.5:3b"])


class ReportTests(unittest.TestCase):
    def test_pending_has_no_scores(self) -> None:
        text = render(pending_runs())
        self.assertIn("Живой прогон ещё не сделан", text)
        self.assertIn("python check_local.py", text)
        self.assertNotIn("Верных ответов:", text)
        self.assertNotIn("deepseek.com", text)

    def test_live_numbers_come_from_payload(self) -> None:
        payload = {
            "live_run": True,
            "complete": True,
            "built_at": "2026-12-09T12:00:00+03:00",
            "model": "qwen2.5:3b",
            "ollama_version": "0.40.21",
            "num_ctx": 2048,
            "num_ctx_source": "env",
            "index": "fixed",
            "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            "mode": "full",
            "weak_context_threshold": 0.45,
            "max_attempts": 3,
            "reduced_strategy": "facts",
            "host": {"os": "Microsoft Windows 11", "cpu_count": 18, "cpu_model": "test", "mem_total_bytes": 1, "mem_available_bytes": 1, "gpu_present": False},
            "rewrite": {"local_choice": "disabled", "note": "выключена"},
            "cloud": {"ran": False, "model": "deepseek-flash", "reason": "ключа не было"},
            "control_full": {
                "q01-brief": {
                    "fits_context": "fit",
                    "format_ok": True,
                    "format_retries": 2,
                    "correct": True,
                    "quotes_verbatim": True,
                    "context": {"char_count": 100},
                }
            },
            "control_reduced": {
                "q01-brief": {
                    "fits_context": "fit",
                    "correct": False,
                    "context": {"char_count": 40},
                }
            },
            "traps_full": {
                "t01-files-port": {
                    "invented": False,
                    "refused": True,
                    "unknown": True,
                    "format_ok": True,
                    "format_retries": 0,
                }
            },
            "summary": {
                "control_full": {
                    "total": 1,
                    "correct": 1,
                    "fit": 1,
                    "overflow": 0,
                    "format_ok": 1,
                    "questions_retried": 1,
                    "format_retries": 2,
                    "latency_sec_mean": 1.5,
                    "latency_sec_sum": 1.5,
                },
                "control_reduced": {"total": 1, "correct": 0},
                "traps_full": {"total": 1, "refused": 1, "invented": 0, "unknown_flag": 1, "refusal_mode": 1},
                "control_cloud": None,
                "traps_cloud": None,
                "context_loss": {
                    "lost": ["q01-brief"],
                    "gained": [],
                    "lost_count": 1,
                    "full_correct": 1,
                    "reduced_correct": 0,
                    "compared": 1,
                },
                "kinds": [
                    {"id": "q01-brief", "kind": "точный код из документа", "local_correct": True, "cloud_correct": None}
                ],
                "full_chars_mean": 100,
                "reduced_chars_mean": 40,
            },
        }
        text = render(payload)
        self.assertIn("1/1", text)
        self.assertIn("q01-brief", text)
        self.assertIn("1,50", text)
        self.assertIn("ключа не было", text)
        self.assertNotIn("9/10", text)


if __name__ == "__main__":
    unittest.main()
