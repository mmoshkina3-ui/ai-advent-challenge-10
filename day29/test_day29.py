"""Проверки дня 29 без живой модели.

Запуск из каталога day29: python -m unittest test_day29.py
"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import paths  # noqa: F401
from bridge import load_day28
from check_opt import main
from metrics import aggregate_questions, fold_stream_objects, median, retrieval_fingerprint, tokens_per_second
from prompts import FEWSHOT_ADDENDUM, NOREFUSE_ADDENDUM, NOREFUSE_RETRY, messages_for, retry_for
from report import pending_runs, render
from runner import collect_retrieval, make_local_agent, run_matrix, unload_all
from choice import choose
from settings import QUESTIONS, RAM_CAP_BYTES, VARIANTS, default_variants

ROOT = Path(__file__).resolve().parent


def _question(qid: str, correct: bool, *, refused: bool = False, fit: str = "fit", ttft: float = 0.4) -> dict:
    return {
        "id": qid,
        "correct": correct,
        "refused": refused,
        "format_ok": True,
        "fits_context": fit,
        "prompt_eval_count": 1800,
        "ttft_sec": ttft,
        "attempts_metrics": [
            {
                "eval_count": 20,
                "eval_duration_ns": 2_000_000_000,
                "ttft_sec": ttft,
                "prompt_eval_count": 1800,
            }
        ],
        "error": "",
    }


def _ok_row(vid: str, correct: int, *, rss: int, speed: float, ttft: float, model: str = "qwen2.5:3b") -> dict:
    questions = []
    for index in range(QUESTIONS):
        questions.append(
            _question(
                f"q{index + 1:02d}",
                index < correct,
                ttft=ttft + index * 0.01,
            )
        )
    summary = aggregate_questions(questions)
    catalog = next(item for item in VARIANTS if item["id"] == vid)
    return {
        "id": vid,
        "status": "ok",
        "model": model,
        "quant": catalog["quant"],
        "num_ctx": catalog["num_ctx"],
        "template": catalog["template"],
        "title": catalog["title"],
        "correct": summary["correct"],
        "total": summary["total"],
        "tokens_per_second": speed,
        "ttft_sec": ttft,
        "peak_rss_bytes": rss,
        "ps_size_bytes": rss // 2,
        "questions": questions,
        "retrieval_fingerprint": "same",
    }


class CatalogTests(unittest.TestCase):
    def test_default_matrix_covers_four_axes(self) -> None:
        defaults = default_variants()
        self.assertEqual(len(defaults), 10)
        by_id = {item["id"]: item for item in VARIANTS}
        self.assertEqual(by_id["quant-3b-q4"]["model"], "qwen2.5:3b")
        self.assertEqual(by_id["quant-3b-q4"]["num_ctx"], 4096)
        self.assertEqual(by_id["quant-3b-q4"]["template"], "base")
        self.assertFalse(by_id["quant-3b-q4"]["pull"])
        self.assertEqual(by_id["quant-3b-q8"]["model"], "qwen2.5:3b-instruct-q8_0")
        self.assertTrue(by_id["quant-3b-q8"]["pull"])
        self.assertEqual(by_id["size-0.5b-q4"]["model"], "qwen2.5:0.5b")
        self.assertEqual(by_id["size-7b-q4"]["model"], "qwen2.5:7b")
        self.assertEqual(by_id["size-7b-q3"]["model"], "qwen2.5:7b-instruct-q3_K_M")
        self.assertEqual(by_id["ctx-2048"]["num_ctx"], 2048)
        self.assertEqual(by_id["ctx-8192"]["num_ctx"], 8192)
        self.assertEqual(by_id["ctx-32768"]["num_ctx"], 32768)
        self.assertFalse(by_id["ctx-32768"]["default"])
        self.assertEqual(by_id["prompt-norefuse"]["template"], "norefuse")
        self.assertEqual(by_id["prompt-fewshot"]["template"], "fewshot")
        self.assertEqual(by_id["prompt-short"]["template"], "short")

    def test_control_questions_are_day24(self) -> None:
        controls, _traps = load_day28()["score"].questions()
        ids = [item["id"] for item in controls]
        self.assertEqual(len(ids), 10)
        self.assertEqual(ids[0], "q01-brief")
        self.assertEqual(ids[-1], "q10-task")

    def test_day28_prompt_span_is_cited(self) -> None:
        payload = json.loads((paths.REPO / "day28" / "runs.json").read_text(encoding="utf-8"))
        counts = [row.get("prompt_eval_count") for row in payload["control_full"].values()]
        self.assertEqual(min(counts), 1734)
        self.assertEqual(max(counts), 2279)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("1734", readme)
        self.assertIn("2279", readme)
        self.assertIn("qwen2.5:3b-instruct-q8_0", readme)
        self.assertIn("qwen2.5:7b-instruct-q3_K_M", readme)
        self.assertIn("--report-only", readme)
        self.assertIn("--variant", readme)

    def test_settings_stay_day29_after_day28_import(self) -> None:
        load_day28()
        import settings

        self.assertTrue(hasattr(settings, "VARIANTS"))
        self.assertFalse(hasattr(settings, "CLOUD_MODEL"))

    def test_agent_does_not_rewrite(self) -> None:
        agent = make_local_agent(object(), None)
        self.assertFalse(agent.rewrite)
        self.assertEqual(agent.strategy, "full")
        self.assertEqual(agent.max_attempts, load_day28()["settings"].MAX_ATTEMPTS)


class MetricTests(unittest.TestCase):
    def test_tokens_per_second_matches_day26(self) -> None:
        measure = load_day28()["bridge"].load_day26()["measure"]
        self.assertEqual(tokens_per_second(10, 2_000_000_000), measure.tokens_per_second(10, 2_000_000_000))
        self.assertIsNone(tokens_per_second(0, 100))
        self.assertIsNone(tokens_per_second(None, 100))

    def test_median_and_stream_fold(self) -> None:
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
        folded = fold_stream_objects(
            [
                (0.01, {"message": {"content": ""}, "done": False}),
                (0.2, {"message": {"content": " {"}, "done": False}),
                (0.4, {"message": {"content": "}"}, "done": True, "eval_count": 4, "eval_duration": 2_000_000_000}),
            ]
        )
        self.assertEqual(folded["ttft_sec"], 0.2)
        self.assertEqual(folded["content"], " {}")
        self.assertEqual(folded["final"]["eval_count"], 4)

    def test_aggregate_sums_attempts_and_keeps_first_ttft(self) -> None:
        questions = [
            _question("q01", True, ttft=1.0),
            _question("q02", False, ttft=0.2),
        ]
        questions[0]["attempts_metrics"].append({"eval_count": 10, "eval_duration_ns": 1_000_000_000})
        summary = aggregate_questions(questions)
        self.assertEqual(summary["correct"], 1)
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["ttft_sec"], 0.6)
        self.assertEqual(summary["ttft_cold_sec"], 1.0)
        self.assertAlmostEqual(summary["tokens_per_second"], 10.0, places=4)

    def test_fingerprint_depends_on_chunk_ids(self) -> None:
        left = {"q01": {"hits": [{"chunk_id": "a"}]}}
        right = {"q01": {"hits": [{"chunk_id": "b"}]}}
        self.assertEqual(retrieval_fingerprint(left), retrieval_fingerprint(left))
        self.assertNotEqual(retrieval_fingerprint(left), retrieval_fingerprint(right))


class SelectTests(unittest.TestCase):
    def test_quality_beats_smaller_model(self) -> None:
        big = _ok_row("size-7b-q4", 6, rss=6_000_000_000, speed=5, ttft=2.0, model="qwen2.5:7b")
        small = _ok_row("quant-3b-q4", 4, rss=2_000_000_000, speed=20, ttft=0.5)
        decision = choose([big, small], default_ids=["quant-3b-q4", "size-7b-q4"])
        self.assertEqual(decision["id"], "size-7b-q4")
        self.assertIn("6 из 10", decision["reason"])

    def test_tie_on_quality_prefers_less_ram_then_speed(self) -> None:
        heavy = _ok_row("quant-3b-q8", 4, rss=4_000_000_000, speed=30, ttft=0.2, model="qwen2.5:3b-instruct-q8_0")
        light = _ok_row("quant-3b-q4", 4, rss=2_000_000_000, speed=10, ttft=0.2)
        decision = choose([heavy, light], default_ids=["quant-3b-q4", "quant-3b-q8"])
        self.assertEqual(decision["id"], "quant-3b-q4")
        close = _ok_row("prompt-short", 4, rss=2_100_000_000, speed=40, ttft=0.9)
        base = _ok_row("quant-3b-q4", 4, rss=2_000_000_000, speed=10, ttft=0.2)
        decision = choose([close, base], default_ids=["quant-3b-q4", "prompt-short"])
        self.assertEqual(decision["id"], "prompt-short")

    def test_cap_and_incomplete_set(self) -> None:
        huge = _ok_row("size-7b-q4", 9, rss=RAM_CAP_BYTES + 1, speed=1, ttft=1, model="qwen2.5:7b")
        small = _ok_row("quant-3b-q4", 3, rss=1_000_000_000, speed=10, ttft=0.5)
        decision = choose([huge, small], default_ids=["quant-3b-q4", "size-7b-q4"])
        self.assertEqual(decision["id"], "quant-3b-q4")
        self.assertIn("отложен", decision["reason"])
        alone = choose([small], default_ids=["quant-3b-q4", "quant-3b-q8"])
        self.assertTrue(alone["provisional"])
        self.assertEqual(alone["id"], "quant-3b-q4")
        empty = choose([], default_ids=["quant-3b-q4"])
        self.assertIsNone(empty["id"])


class PromptTests(unittest.TestCase):
    def test_base_is_day28_and_others_add_one_change(self) -> None:
        day28 = load_day28()
        question = "Какой код?"
        context = "Фрагмент с кодом ORCH-20-BRIEF."
        base = day28["prompts"].build_messages(question, context, "full")

        def builder(q: str, c: str, s: str) -> list[dict[str, str]]:
            return day28["prompts"].build_messages(q, c, s)

        self.assertEqual(messages_for("base", question, context, "full", builder), base)
        short = messages_for("short", question, context, "full", builder)
        self.assertLess(len(short[0]["content"]) + len(short[1]["content"]), len(base[0]["content"]) + len(base[1]["content"]))
        self.assertIn("quotes", short[0]["content"])
        few = messages_for("fewshot", question, context, "full", builder)
        self.assertTrue(few[0]["content"].startswith(base[0]["content"]))
        self.assertIn("DEMO-FORMAT-17", few[0]["content"])
        self.assertEqual(few[1]["content"], base[1]["content"])
        strict = messages_for("norefuse", question, context, "full", builder)
        self.assertIn(NOREFUSE_ADDENDUM, strict[0]["content"])
        self.assertIn(FEWSHOT_ADDENDUM, few[0]["content"])
        self.assertEqual(retry_for("base", ["нет поля"], day28["prompts"].retry_note), day28["prompts"].retry_note(["нет поля"]))
        self.assertIn(NOREFUSE_RETRY.strip(), retry_for("norefuse", ["нет поля"], day28["prompts"].retry_note))


class RunnerTests(unittest.TestCase):
    def _hit(self) -> dict:
        return {
            "chunk_id": "fixed:articles/day20-orchestration.md:0007",
            "source": "articles/day20-orchestration.md",
            "section": "Живые прогоны",
            "text": "В брифе brief.txt был код ORCH-20-BRIEF.",
            "vector_score": 0.9,
            "score": 0.9,
            "origins": ["vector"],
        }

    def test_search_once_and_templates_share_hits(self) -> None:
        day28 = load_day28()
        specs, _traps = day28["score"].questions()
        calls: list[str] = []

        class Retriever:
            def retrieve(self, question, rewritten_query=None, mode=None):
                calls.append(question)
                return type(
                    "Pack",
                    (),
                    {
                        "hits": [self_hit],
                        "search_query": question,
                        "rewritten_query": rewritten_query,
                        "mode": mode,
                        "index_name": "fixed",
                        "dropped": 0,
                    },
                )()

        self_hit = self._hit()
        agent = make_local_agent(object(), Retriever())
        retrieval = collect_retrieval(agent, specs)
        self.assertEqual(len(calls), 10)
        self.assertEqual(len(retrieval), 10)
        self.assertIn("ORCH-20-BRIEF", retrieval["q01-brief"]["hits"][0]["text"])

        class Stub:
            def __init__(self) -> None:
                self.calls: list[dict] = []
                self.traces: list[dict] = []
                self.model = "qwen2.5:3b"
                self.backend = "ollama"
                self.num_ctx = 4096

            def complete(self, messages, *, schema=None, json_mode=True):
                self.calls.append({"messages": messages, "schema": schema})
                self.traces.append(
                    {
                        "ttft_sec": 0.3,
                        "eval_count": 8,
                        "eval_duration_ns": 1_000_000_000,
                        "tokens_per_second": 8,
                        "prompt_eval_count": 100,
                        "peak_rss_bytes": 50_000_000,
                        "ps_size_bytes": 40_000_000,
                        "load_seconds": 1.5,
                    }
                )
                content = json.dumps(
                    {
                        "answer": "Не знаю. В фрагментах этого нет.",
                        "unknown": True,
                        "sources": [],
                        "quotes": [],
                    },
                    ensure_ascii=False,
                )
                return day28["ollama"].Generation(
                    content=content,
                    prompt_eval_count=100,
                    eval_count=8,
                    latency_sec=0.3,
                    model=self.model,
                    backend="ollama",
                    num_ctx=self.num_ctx,
                    format_mode="schema",
                )

        stub = Stub()
        unloads: list[int] = []
        variants = [
            next(item for item in VARIANTS if item["id"] == "quant-3b-q4"),
            next(item for item in VARIANTS if item["id"] == "prompt-norefuse"),
        ]
        rows = run_matrix(
            variants,
            specs,
            retrieval,
            make_chat=lambda variant: stub,
            unload=lambda: unloads.append(1) or "",
        )
        self.assertEqual(len(calls), 10)
        self.assertEqual(len(stub.calls), 20)
        self.assertEqual(unloads, [1, 1, 1])
        self.assertEqual(rows[0]["status"], "ok")
        self.assertEqual(rows[0]["correct"] if "correct" in rows[0] else None, None)
        from metrics import aggregate_questions as agg

        self.assertEqual(agg(rows[0]["questions"])["correct"], 0)
        self.assertEqual(rows[0]["peak_rss_bytes"], 50_000_000)
        self.assertEqual(rows[1]["template"], "norefuse")
        packed = day28["context"].pack_full(retrieval["q01-brief"]["hits"])
        expected = day28["prompts"].build_messages(specs[0]["question"], packed.text, "full")
        self.assertEqual(stub.calls[0]["messages"], expected)
        self.assertIn(NOREFUSE_ADDENDUM, stub.calls[10]["messages"][0]["content"])
        self.assertEqual(stub.calls[10]["messages"][1]["content"], expected[1]["content"])
        self.assertEqual(stub.calls[0]["messages"][1]["content"], stub.calls[10]["messages"][1]["content"])

    def test_unload_clears_ps(self) -> None:
        class Transport:
            def __init__(self) -> None:
                self.loaded = ["qwen2.5:7b"]

            def ps(self):
                return 200, {"models": [{"name": name, "size": 10} for name in self.loaded]}

            def unload(self, name, timeout=60):
                self.loaded = [item for item in self.loaded if item != name]
                return 200, {}

        transport = Transport()
        self.assertEqual(unload_all(transport, pause=0.0), "")
        self.assertEqual(transport.loaded, [])

    def test_model_error_is_recorded(self) -> None:
        class Boom:
            traces: list[dict] = []
            backend = "ollama"
            model = "qwen2.5:3b"
            num_ctx = 2048

            def complete(self, *_args, **_kwargs):
                raise RuntimeError("сломанный ответ")

        spec = {"id": "q01-brief", "question": "Какой код?", "must": ["ORCH-20-BRIEF"], "any_of": [], "words": [], "evidence": []}
        retrieval = {"q01-brief": {"question": spec["question"], "hits": [self._hit()], "meta": {}}}
        variant = dict(next(item for item in VARIANTS if item["id"] == "ctx-2048"))
        rows = run_matrix([variant], [spec], retrieval, make_chat=lambda _variant: Boom(), unload=lambda: "")
        self.assertEqual(rows[0]["status"], "error")
        self.assertIn("сломанный ответ", rows[0]["questions"][0]["error"])


class StreamTests(unittest.TestCase):
    def test_streaming_chat_records_ttft_and_rss(self) -> None:
        body: dict = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                body.clear()
                body.update(json.loads(raw.decode("utf-8")))
                lines = [
                    {"message": {"role": "assistant", "content": ""}, "done": False},
                    {"message": {"role": "assistant", "content": "{"}, "done": False},
                    {
                        "message": {"role": "assistant", "content": "}"},
                        "done": True,
                        "eval_count": 4,
                        "eval_duration": 2_000_000_000,
                        "prompt_eval_count": 50,
                        "prompt_eval_duration": 1_000_000_000,
                        "load_duration": 100_000_000,
                        "done_reason": "stop",
                    },
                ]
                payload = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, _format: str, *_args) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            from chat import MeasuringChat

            host = f"http://127.0.0.1:{server.server_address[1]}"
            chat = MeasuringChat(
                "qwen2.5:3b",
                host=host,
                num_ctx=2048,
                timeout=5,
                transport=object(),
                read_rss=lambda: 4096,
                read_available=lambda: 100,
                read_ps=lambda: {"size": 8192, "context_length": 2048},
            )
            generated = chat.complete([{"role": "user", "content": "ping"}])
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(body.get("stream"))
        self.assertEqual(body["options"]["num_ctx"], 2048)
        self.assertEqual(body["options"]["seed"], load_day28()["settings"].SEED)
        self.assertEqual(body["keep_alive"], load_day28()["settings"].KEEP_ALIVE)
        self.assertIsInstance(body.get("format"), dict)
        self.assertEqual(generated.content, "{}")
        self.assertEqual(generated.eval_count, 4)
        self.assertEqual(len(chat.traces), 1)
        self.assertIsInstance(chat.traces[0]["ttft_sec"], float)
        self.assertGreater(chat.traces[0]["ttft_sec"], 0)
        self.assertEqual(chat.traces[0]["peak_rss_bytes"], 4096)
        self.assertEqual(chat.traces[0]["ps_size_bytes"], 8192)
        self.assertEqual(chat.traces[0]["tokens_per_second"], 2.0)


class ReportTests(unittest.TestCase):
    def test_pending_report_has_no_measurements(self) -> None:
        text = render(pending_runs())
        self.assertIn("Живого прогона дня 29 не было", text)
        self.assertNotIn("Пик RSS", text)
        self.assertNotIn("Q8_0 дал", text)

    def test_committed_runs_are_the_live_windows_measurement(self) -> None:
        payload = json.loads((ROOT / "runs.json").read_text(encoding="utf-8"))
        self.assertTrue(payload["live_run"])
        self.assertTrue(payload["complete"])
        self.assertEqual(payload["finished_at"], "2026-12-11T17:59:50+03:00")
        self.assertEqual(len(payload["variants"]), 10)
        chosen = payload["variants"]["size-7b-q3"]
        self.assertEqual(chosen["model"], "qwen2.5:7b-instruct-q3_K_M")
        self.assertEqual(chosen["num_ctx"], 4096)
        self.assertEqual(chosen["template"], "base")
        self.assertEqual(chosen["summary"]["correct"], 3)
        self.assertEqual(chosen["summary"]["total"], 10)
        report = (ROOT / "report.md").read_text(encoding="utf-8")
        self.assertIn(
            "Выбран size-7b-q3: модель qwen2.5:7b-instruct-q3_K_M, квантование Q3_K_M, "
            "окно 4096, шаблон base. Верных 3 из 10, память 4,88 ГиБ, скорость 3,0 ток/с, "
            "до первого токена 96,87 с.",
            report,
        )

    def test_live_report_uses_questions_not_a_stored_lie(self) -> None:
        questions = [_question(f"q{index + 1:02d}", index == 0) for index in range(QUESTIONS)]
        variant = {
            "id": "quant-3b-q4",
            "title": "3b Q4",
            "model": "qwen2.5:3b",
            "quant": "Q4_K_M",
            "num_ctx": 4096,
            "template": "base",
            "status": "ok",
            "correct": 9,
            "peak_rss_bytes": 2_000_000_000,
            "ps_size_bytes": 1_500_000_000,
            "retrieval_fingerprint": "abc",
            "questions": questions,
        }
        payload = {
            "day": 29,
            "live_run": True,
            "complete": False,
            "finished_at": "2026-12-11T12:00:00+03:00",
            "ollama_version": "0.0.0-test",
            "ollama_host": "http://127.0.0.1:11434",
            "hardware": {"cpu_model": "Test", "cpu_count": 4, "mem_total_bytes": 16 * 1024 ** 3},
            "retrieval": {"fingerprint": "abc", "questions": {}},
            "variants": {"quant-3b-q4": variant},
        }
        text = render(payload)
        self.assertIn("1/10", text)
        self.assertNotIn("9/10", text)
        self.assertIn("Пик RSS", text)
        self.assertIn("предварительн", text)
        self.assertIn("qwen2.5:3b", text)

    def test_prompt_section_names_flips(self) -> None:
        from report import prompt_advice

        base_q = [_question(f"q{index + 1:02d}", index == 0) for index in range(QUESTIONS)]
        other_q = [_question(f"q{index + 1:02d}", index in {0, 1}) for index in range(QUESTIONS)]
        base = {"status": "ok", "correct": 1, "total": 10, "refused": 8, "format_ok": 10, "questions": base_q}
        other = {"status": "ok", "correct": 2, "total": 10, "refused": 7, "format_ok": 10, "questions": other_q}
        text = prompt_advice({"quant-3b-q4": base, "prompt-norefuse": other})
        self.assertIn("q02", text)
        self.assertIn("добавил верные", text)


class CliTests(unittest.TestCase):
    def test_list_and_unknown_variant_do_not_need_ollama(self) -> None:
        from io import StringIO
        from contextlib import redirect_stdout

        buffer = StringIO()
        with redirect_stdout(buffer):
            code = main(["--list"])
        self.assertEqual(code, 0)
        self.assertIn("qwen2.5:3b-instruct-q8_0", buffer.getvalue())
        buffer = StringIO()
        with redirect_stdout(buffer):
            code = main(["--variant", "нет-такого"])
        self.assertEqual(code, 2)
        self.assertIn("Неизвестный вариант", buffer.getvalue())

    def test_ollama_down_does_not_write_runs(self) -> None:
        import tempfile
        from io import StringIO
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs.json"
            report = Path(tmp) / "report.md"
            runs.write_text('{"marker": 1}\n', encoding="utf-8")
            buffer = StringIO()
            with redirect_stdout(buffer):
                code = main(
                    [
                        "--host",
                        "http://127.0.0.1:9",
                        "--runs",
                        str(runs),
                        "--report-out",
                        str(report),
                    ]
                )
            self.assertEqual(code, 2)
            self.assertEqual(runs.read_text(encoding="utf-8"), '{"marker": 1}\n')
            self.assertFalse(report.exists())
            text = buffer.getvalue()
            self.assertIn("Ollama не отвечает", text)
            self.assertIn("Живой прогон не записан", text)

    def test_report_only_rewrites_report_and_leaves_runs(self) -> None:
        import tempfile
        from io import StringIO
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs.json"
            report = Path(tmp) / "report.md"
            payload = pending_runs()
            runs.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            before = runs.read_text(encoding="utf-8")
            buffer = StringIO()
            with redirect_stdout(buffer):
                code = main(["--report-only", "--runs", str(runs), "--report-out", str(report)])
            self.assertEqual(code, 0)
            self.assertEqual(runs.read_text(encoding="utf-8"), before)
            self.assertIn("Живого прогона дня 29 не было", report.read_text(encoding="utf-8"))
            self.assertIn("Отчёт обновлён", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
