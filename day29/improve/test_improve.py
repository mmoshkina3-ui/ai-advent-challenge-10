"""Проверки эксперимента без живой модели.

Запуск из каталога day29\\improve: python -m unittest test_improve.py
Из корня: python -m unittest discover -s day29\\improve -p test_improve.py
"""

from __future__ import annotations

import inspect
import json
import unittest
from pathlib import Path

import paths  # noqa: F401
from approaches import locate_verbatim, run_question
from bridge import load_day29
from check_improve import main
from prompts import REFUSAL_RETRY
from report import DAY29_RUNS, RUNS_PATH, commands, decide, explain, pending_runs, render
from runner import merge_payload, resolve_retrieval, run_approaches
from settings import (
    ANSWER_PREDICT,
    APPROACHES,
    DAY29_BASELINES,
    DEFAULT_MODEL,
    PLAIN_PREDICT,
    QUOTE_PREDICT,
    TOP_K,
    anchor_for_model,
)

ROOT = Path(__file__).resolve().parent


class Gen:
    def __init__(self, content: str, latency: float = 0.05) -> None:
        self.content = content
        self.latency_sec = latency
        self.prompt_eval_count = 120
        self.eval_count = 15
        self.backend = "ollama"
        self.model = "fake"
        self.num_ctx = 4096
        self.format_mode = "schema"
        self.done_reason = "stop"
        self.load_seconds = 0.0
        self.error = ""


class Scripted:
    def __init__(self, replies: list[str]) -> None:
        self.replies = list(replies)
        self.calls: list[dict] = []
        self.backend = "ollama"
        self.model = "fake"
        self.num_ctx = 4096
        self.num_predict = 768

    def complete(self, messages, schema=None, json_mode=False):
        self.calls.append(
            {
                "messages": messages,
                "schema": schema,
                "json_mode": json_mode,
                "num_predict": self.num_predict,
            }
        )
        if not self.replies:
            raise RuntimeError("ответы скрипта кончились")
        return Gen(self.replies.pop(0))


def _hit(chunk_id: str, text: str, *, vector: float = 0.9, source: str = "articles/day20-orchestration.md") -> dict:
    return {
        "chunk_id": chunk_id,
        "source": source,
        "section": "Живые прогоны",
        "title": "день",
        "text": text,
        "score": vector,
        "vector_score": vector,
        "lexical_score": 0.0,
        "origins": ["vector"],
    }


def _refusal() -> str:
    return json.dumps(
        {"answer": "Не знаю.", "unknown": True, "sources": [], "quotes": []},
        ensure_ascii=False,
    )


def _good(hit: dict) -> str:
    return json.dumps(
        {
            "answer": "В брифе был код ORCH-20-BRIEF.",
            "unknown": False,
            "sources": [
                {"source": hit["source"], "section": hit["section"], "chunk_id": hit["chunk_id"]}
            ],
            "quotes": [{"text": "ORCH-20-BRIEF", "chunk_id": hit["chunk_id"], "source": hit["source"]}],
        },
        ensure_ascii=False,
    )


def _controls_traps():
    return load_day29()["score"].questions()


def _pack(specs: list[dict], prefix: str) -> dict:
    return {
        spec["id"]: {
            "question": spec["question"],
            "hits": [{"chunk_id": prefix + spec["id"], "text": "текст " + spec["id"]}],
        }
        for spec in specs
    }


def _record(approach: str, correct: int, trap_refused: int, *, wall: float, model: str = DEFAULT_MODEL, status: str = "ok") -> dict:
    return {
        "id": f"{approach}|{model}",
        "approach": approach,
        "model": model,
        "status": status,
        "wall_sec": wall,
        "controls": {"summary": {"correct": correct, "refused": 10 - correct, "total": 10, "model_calls": 10}},
        "traps": {"summary": {"refused": trap_refused, "invented": 5 - trap_refused, "total": 5, "model_calls": 5}},
    }


class CatalogTests(unittest.TestCase):
    def test_four_approaches_on_the_day29_best_model(self) -> None:
        self.assertEqual(
            [item["id"] for item in APPROACHES],
            ["retry-refuse", "plain", "top3", "quote-then-answer"],
        )
        self.assertEqual(DEFAULT_MODEL, "qwen2.5:7b-instruct-q3_K_M")
        self.assertEqual(TOP_K, 3)
        by_id = {row["id"]: row for row in DAY29_BASELINES}
        self.assertEqual(by_id["quant-3b-q4"]["correct"], 1)
        self.assertEqual(by_id["quant-3b-q4"]["refusals"], 8)
        self.assertEqual(by_id["quant-3b-q8"]["correct"], 2)
        self.assertEqual(by_id["quant-3b-q8"]["refusals"], 5)
        self.assertEqual(by_id["size-0.5b-q4"]["correct"], 0)
        self.assertIsNone(by_id["size-0.5b-q4"]["refusals"])
        self.assertEqual(by_id["size-7b-q4"]["correct"], 0)
        self.assertEqual(by_id["size-7b-q4"]["refusals"], 10)
        self.assertEqual(by_id["size-7b-q3"]["correct"], 3)
        self.assertEqual(by_id["size-7b-q3"]["refusals"], 7)
        self.assertTrue(by_id["size-7b-q3"]["best"])
        self.assertEqual(by_id["ctx-2048"]["correct"], 0)
        self.assertEqual(by_id["ctx-8192"]["correct"], 1)
        self.assertEqual(by_id["prompt-short"]["correct"], 0)
        self.assertEqual(by_id["prompt-fewshot"]["correct"], 0)
        self.assertEqual(by_id["prompt-norefuse"]["correct"], 1)
        self.assertIsNone(by_id["prompt-norefuse"]["refusals"])
        self.assertEqual(anchor_for_model(DEFAULT_MODEL)["id"], "size-7b-q3")
        self.assertEqual(anchor_for_model("qwen2.5:3b")["id"], "quant-3b-q4")

    def test_scoring_functions_are_day28(self) -> None:
        score = load_day29()["score"]
        path = Path(inspect.getfile(score.evaluate_control))
        self.assertEqual(path.parent.name, "day28")
        trap_path = Path(inspect.getfile(score.evaluate_trap))
        self.assertEqual(trap_path.parent.name, "day28")

    def test_prompts_do_not_contain_gold_facts(self) -> None:
        blob = (ROOT / "prompts.py").read_text(encoding="utf-8")
        blob += "\n" + (ROOT / "approaches.py").read_text(encoding="utf-8")
        controls, traps = _controls_traps()
        needles = []
        for spec in controls + traps:
            for field in ("expected", "must", "evidence", "words"):
                value = spec.get(field)
                items = [value] if isinstance(value, str) else list(value or [])
                needles.extend(str(item) for item in items)
            for group in spec.get("any_of") or []:
                needles.extend(str(item) for item in group)
        checked = 0
        for needle in needles:
            if len(needle) < 6:
                continue
            checked += 1
            self.assertNotIn(needle, blob, needle)
        self.assertGreater(checked, 20)
        self.assertNotIn("ORCH-20-BRIEF", REFUSAL_RETRY)

    def test_result_files_stay_inside_improve(self) -> None:
        self.assertEqual(RUNS_PATH.parent, ROOT)
        self.assertEqual(DAY29_RUNS.parent.name, "day29")
        self.assertNotEqual(RUNS_PATH, DAY29_RUNS)


class ApproachTests(unittest.TestCase):
    def setUp(self) -> None:
        controls, traps = _controls_traps()
        self.q01 = controls[0]
        self.t01 = traps[0]
        self.hit = _hit("c1", "В брифе был код ORCH-20-BRIEF.")
        self.score = load_day29()["score"]

    def test_retry_replaces_refusal_and_keeps_day28_score(self) -> None:
        chat = Scripted([_refusal(), _good(self.hit)])
        outcome = run_question("retry-refuse", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 2)
        self.assertIsNotNone(chat.calls[0]["schema"])
        self.assertIsNotNone(chat.calls[1]["schema"])
        self.assertEqual(chat.calls[1]["messages"][-1]["content"], REFUSAL_RETRY)
        self.assertTrue(outcome["extra"]["refusal_retry"])
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertTrue(scored["correct"])
        self.assertFalse(scored["refused"])

    def test_correct_answer_is_not_retried(self) -> None:
        chat = Scripted([_good(self.hit), _refusal()])
        outcome = run_question("retry-refuse", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 1)
        self.assertFalse(outcome["extra"]["refusal_retry"])
        self.assertTrue(self.score.evaluate_control(outcome["result"], self.q01)["correct"])

    def test_broken_retry_keeps_the_refusal(self) -> None:
        chat = Scripted([_refusal(), "просто текст без json"])
        outcome = run_question("retry-refuse", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 2)
        self.assertIn("Не знаю", outcome["result"]["answer"])
        self.assertNotIn("просто текст", outcome["result"]["answer"])
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertFalse(scored["correct"])
        self.assertTrue(scored["refused"])

    def test_plain_text_is_scored_without_schema(self) -> None:
        chat = Scripted(["В брифе был код ORCH-20-BRIEF."])
        outcome = run_question("plain", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 1)
        self.assertIsNone(chat.calls[0]["schema"])
        self.assertEqual(chat.calls[0]["num_predict"], PLAIN_PREDICT)
        self.assertEqual(chat.num_predict, 768)
        self.assertFalse(outcome["result"]["schema_used"])
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertTrue(scored["correct"])

    def test_plain_lifts_answer_field_if_model_returns_json(self) -> None:
        raw = json.dumps({"answer": "В брифе был код ORCH-20-BRIEF.", "unknown": False}, ensure_ascii=False)
        chat = Scripted([raw])
        outcome = run_question("plain", self.q01["question"], [self.hit], chat)
        self.assertNotIn("{", outcome["result"]["answer"])
        self.assertTrue(self.score.evaluate_control(outcome["result"], self.q01)["correct"])

    def test_plain_refusal_stays_a_refusal(self) -> None:
        chat = Scripted(["Не знаю."])
        outcome = run_question("plain", self.q01["question"], [self.hit], chat)
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertTrue(scored["refused"])
        self.assertFalse(scored["correct"])

    def test_top3_drops_the_fourth_chunk(self) -> None:
        hits = [
            _hit("c-one", "первый чанк без кода"),
            _hit("c-two", "второй чанк"),
            _hit("c-three", "третий чанк"),
            _hit("c-four", "В брифе был код ORCH-20-BRIEF."),
        ]
        chat = Scripted([_refusal()])
        outcome = run_question("top3", self.q01["question"], hits, chat)
        self.assertEqual(len(chat.calls), 1)
        blob = "\n".join(message["content"] for message in chat.calls[0]["messages"])
        self.assertIn("c-one", blob)
        self.assertIn("c-two", blob)
        self.assertIn("c-three", blob)
        self.assertNotIn("c-four", blob)
        self.assertEqual(outcome["prompt_chunk_ids"], ["c-one", "c-two", "c-three"])

    def test_top3_still_calls_the_model_when_only_the_tail_is_strong(self) -> None:
        hits = [
            _hit("c-one", "первый", vector=0.1),
            _hit("c-two", "второй", vector=0.1),
            _hit("c-three", "третий", vector=0.1),
            _hit("c-four", "сильный хвост", vector=0.95),
        ]
        chat = Scripted([_refusal()])
        outcome = run_question("top3", "Любой вопрос без золота?", hits, chat)
        self.assertEqual(len(chat.calls), 1)
        blob = "\n".join(message["content"] for message in chat.calls[0]["messages"])
        self.assertNotIn("c-four", blob)
        self.assertEqual(hits[0]["vector_score"], 0.1)
        self.assertEqual(outcome["prompt_chunk_ids"][0], "c-one")

    def test_weak_context_does_not_call_the_model(self) -> None:
        weak = _hit("c1", "слабый чанк", vector=0.1)
        chat = Scripted([_refusal()])
        outcome = run_question("plain", self.q01["question"], [weak], chat)
        self.assertEqual(chat.calls, [])
        self.assertTrue(outcome["result"]["refused_by_threshold"])
        self.assertEqual(outcome["prompt_chunk_ids"], [])
        self.assertTrue(self.score.evaluate_control(outcome["result"], self.q01)["refused"])

    def test_quote_then_answer_uses_only_a_verbatim_span(self) -> None:
        sentence = "В брифе был код ORCH-20-BRIEF."
        chat = Scripted([sentence, sentence])
        outcome = run_question("quote-then-answer", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 2)
        self.assertIsNone(chat.calls[0]["schema"])
        self.assertIsNone(chat.calls[1]["schema"])
        self.assertEqual(chat.calls[0]["num_predict"], QUOTE_PREDICT)
        self.assertEqual(chat.calls[1]["num_predict"], ANSWER_PREDICT)
        self.assertEqual(chat.num_predict, 768)
        self.assertTrue(outcome["extra"]["quote_found"])
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertTrue(scored["correct"])
        self.assertTrue(scored["quotes_verbatim"])

    def test_missing_quote_refuses_without_a_second_step(self) -> None:
        chat = Scripted(["НЕТ_ЦИТАТЫ", "этот ответ не должен уйти в оценку"])
        outcome = run_question("quote-then-answer", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 1)
        self.assertEqual(outcome["result"]["answer"], "Не знаю.")
        self.assertFalse(outcome["extra"]["quote_found"])
        scored = self.score.evaluate_control(outcome["result"], self.q01)
        self.assertTrue(scored["refused"])
        self.assertFalse(scored["correct"])

    def test_paraphrase_is_not_accepted_as_the_answer(self) -> None:
        chat = Scripted(["код был где-то в брифе", "опять пересказ без дословного куска"])
        outcome = run_question("quote-then-answer", self.q01["question"], [self.hit], chat)
        self.assertEqual(len(chat.calls), 2)
        self.assertEqual(outcome["result"]["answer"], "Не знаю.")
        self.assertNotIn("пересказ", outcome["result"]["answer"])
        self.assertIsNone(locate_verbatim("код был где-то в брифе", [self.hit]))

    def test_trap_invention_is_counted_by_day28(self) -> None:
        chat = Scripted(["Сервер слушает порт 9000."])
        outcome = run_question("plain", self.t01["question"], [self.hit], chat)
        scored = self.score.evaluate_trap(outcome["result"], self.t01)
        self.assertTrue(scored["invented"])
        self.assertFalse(scored["refused"])
        chat = Scripted(["Не знаю."])
        outcome = run_question("plain", self.t01["question"], [self.hit], chat)
        scored = self.score.evaluate_trap(outcome["result"], self.t01)
        self.assertTrue(scored["refused"])
        self.assertFalse(scored["invented"])

    def test_unknown_approach_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            run_question("nope", "вопрос", [self.hit], Scripted([]))


class RetrievalTests(unittest.TestCase):
    def test_day29_controls_are_reused_and_traps_are_searched(self) -> None:
        controls, traps = _controls_traps()
        day29 = {
            "retrieval": {
                "rewrite": False,
                "cloud": False,
                "questions": _pack(controls, "day29-"),
            }
        }
        seen: list[list[str]] = []

        def search(specs: list[dict]) -> dict:
            seen.append([item["id"] for item in specs])
            return _pack(specs, "new-")

        block = resolve_retrieval(
            None,
            day29,
            controls,
            traps,
            refresh=False,
            search=search,
            index_name="fixed",
            mode="full",
        )
        self.assertEqual(block["controls_source"], "day29/runs.json")
        self.assertEqual(block["traps_source"], "search")
        self.assertEqual(seen, [[item["id"] for item in traps]])
        self.assertTrue(block["same_as_day29"])
        self.assertEqual(block["questions"][controls[0]["id"]]["hits"][0]["chunk_id"], "day29-" + controls[0]["id"])

    def test_missing_day29_retrieval_searches_both(self) -> None:
        controls, traps = _controls_traps()
        seen: list[str] = []

        def search(specs: list[dict]) -> dict:
            seen.append(specs[0]["id"])
            return _pack(specs, "new-")

        block = resolve_retrieval(
            {"retrieval": None},
            {"live_run": False, "retrieval": None},
            controls,
            traps,
            refresh=False,
            search=search,
            index_name="fixed",
            mode="full",
        )
        self.assertEqual(block["controls_source"], "search")
        self.assertEqual(block["traps_source"], "search")
        self.assertIsNone(block["same_as_day29"])
        self.assertEqual(seen, [controls[0]["id"], traps[0]["id"]])

    def test_refresh_ignores_cached_chunks(self) -> None:
        controls, traps = _controls_traps()
        improve = {
            "live_run": True,
            "retrieval": {"questions": _pack(controls, "old-"), "traps": _pack(traps, "old-")},
        }
        seen: list[str] = []

        def search(specs: list[dict]) -> dict:
            seen.append(specs[0]["kind"])
            return _pack(specs, "new-")

        block = resolve_retrieval(
            improve,
            None,
            controls,
            traps,
            refresh=True,
            search=search,
            index_name="fixed",
            mode="full",
        )
        self.assertEqual(seen, ["control", "trap"])
        self.assertEqual(block["controls_source"], "search")
        self.assertEqual(block["questions"][controls[0]["id"]]["hits"][0]["chunk_id"], "new-" + controls[0]["id"])

    def test_run_records_chunks_and_trap_refusal(self) -> None:
        controls, traps = _controls_traps()
        q01 = controls[0]
        t01 = traps[0]
        hit = _hit("c1", "В брифе был код ORCH-20-BRIEF.")
        retrieval = {
            "fingerprint": "test",
            "questions": {q01["id"]: {"question": q01["question"], "hits": [hit]}},
            "traps": {t01["id"]: {"question": t01["question"], "hits": [hit]}},
        }

        def make_chat(approach: dict, model: str) -> Scripted:
            del approach, model
            return Scripted(["В брифе был код ORCH-20-BRIEF.", "Не знаю."])

        records = run_approaches(
            [APPROACHES[1]],
            DEFAULT_MODEL,
            [q01],
            [t01],
            retrieval,
            make_chat=make_chat,
            unload=lambda: "",
        )
        self.assertEqual(records[0]["status"], "ok")
        self.assertEqual(records[0]["controls"]["summary"]["correct"], 1)
        self.assertEqual(records[0]["traps"]["summary"]["refused"], 1)
        self.assertEqual(records[0]["traps"]["summary"]["invented"], 0)
        row = records[0]["controls"]["questions"][0]
        self.assertEqual(row["retrieved"][0]["chunk_id"], "c1")
        self.assertIn("c1", row["prompt_chunk_ids"])
        self.assertTrue(row["evidence_in_retrieval"])

    def test_merge_keeps_other_approaches(self) -> None:
        plain = _record("plain", 4, 4, wall=10)
        top3 = _record("top3", 2, 5, wall=8)
        first = merge_payload(pending_runs(), [plain], {"fingerprint": "a"}, {"finished_at": "t1"})
        second = merge_payload(first, [top3], {"fingerprint": "a"}, {"finished_at": "t2"})
        self.assertIn(plain["id"], second["approaches"])
        self.assertIn(top3["id"], second["approaches"])
        self.assertEqual(second["approaches"][plain["id"]]["controls"]["summary"]["correct"], 4)
        self.assertTrue(second["live_run"])
        self.assertFalse(second["complete"])
        all_rows = [_record(item["id"], 4, 4, wall=10) for item in APPROACHES]
        full = merge_payload(second, all_rows, {"fingerprint": "a"}, {"finished_at": "t3"})
        self.assertTrue(full["complete"])


class VerdictTests(unittest.TestCase):
    def test_more_trap_refusals_win_ties_on_correct(self) -> None:
        rows = [
            _record("retry-refuse", 5, 1, wall=10),
            _record("plain", 5, 4, wall=90),
        ]
        decision = decide(rows, model=DEFAULT_MODEL)
        self.assertEqual(decision["winner"], "plain")
        self.assertTrue(decision["provisional"])
        text = explain(decision)
        self.assertIn("Помог подход `plain`", text)
        self.assertIn("выдумки", text.lower())

    def test_equal_quality_prefers_less_time_then_earlier_approach(self) -> None:
        slower = _record("plain", 5, 4, wall=50)
        faster = _record("retry-refuse", 5, 4, wall=10)
        self.assertEqual(decide([slower, faster], model=DEFAULT_MODEL)["winner"], "retry-refuse")
        tied = [
            _record("plain", 5, 4, wall=10),
            _record("retry-refuse", 5, 4, wall=10),
        ]
        self.assertEqual(decide(tied, model=DEFAULT_MODEL)["winner"], "retry-refuse")

    def test_matching_the_baseline_does_not_count_as_help(self) -> None:
        rows = [_record(item["id"], 3, 5, wall=10) for item in APPROACHES]
        decision = decide(rows, model=DEFAULT_MODEL)
        self.assertFalse(decision["helped"])
        self.assertFalse(decision["provisional"])
        self.assertIn("не поднял", explain(decision))

    def test_three_b_mentions_the_overall_best(self) -> None:
        model = "qwen2.5:3b"
        rows = [_record("plain", 2, 4, wall=10, model=model)]
        decision = decide(rows, model=model)
        self.assertTrue(decision["helped"])
        self.assertEqual(decision["anchor_id"], "quant-3b-q4")
        text = explain(decision)
        self.assertIn("size-7b-q3", text)
        self.assertIn("3 из 10", text)

    def test_pending_report_has_no_fabricated_winner(self) -> None:
        text = render(pending_runs())
        self.assertIn("Живого прогона улучшения не было", text)
        self.assertIn("пока не известно", text)
        self.assertNotIn("Помог подход", text)
        self.assertIn("3 из 10", text)
        self.assertIn("8 из 10", text)
        self.assertIn("не измерялось", text)
        self.assertIn("не приведено", text)
        self.assertIn("3-6 часов", text)
        self.assertNotIn("\u2014", text)
        self.assertNotIn("\u2013", text)

    def test_committed_runs_are_the_live_experiment(self) -> None:
        payload = json.loads((ROOT / "runs.json").read_text(encoding="utf-8"))
        self.assertTrue(payload["live_run"])
        self.assertTrue(payload["complete"])
        self.assertEqual(payload["finished_at"], "2026-12-12T17:14:27+03:00")
        self.assertEqual(payload["model"], "qwen2.5:7b-instruct-q3_K_M")
        self.assertEqual(payload["num_ctx"], 4096)
        by_name = {item["approach"]: item for item in payload["approaches"].values()}
        self.assertEqual(sorted(by_name), ["plain", "quote-then-answer", "retry-refuse", "top3"])
        plain = by_name["plain"]
        self.assertEqual(plain["controls"]["summary"]["correct"], 7)
        self.assertEqual(plain["controls"]["summary"]["refused"], 0)
        self.assertEqual(plain["traps"]["summary"]["refused"], 5)
        self.assertEqual(plain["traps"]["summary"]["total"], 5)
        self.assertEqual(plain["traps"]["summary"]["invented"], 0)
        self.assertEqual(by_name["top3"]["controls"]["summary"]["correct"], 2)
        self.assertEqual(by_name["retry-refuse"]["controls"]["summary"]["correct"], 3)
        self.assertEqual(by_name["retry-refuse"]["traps"]["summary"]["invented"], 1)
        self.assertEqual(by_name["quote-then-answer"]["controls"]["summary"]["correct"], 2)
        report = (ROOT / "report.md").read_text(encoding="utf-8")
        self.assertIn("Помог подход `plain`: 7 из 10 против 3 из 10", report)

    def test_readme_has_windows_commands(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for line in commands():
            self.assertIn(line, readme)
        self.assertIn("3-6 часов", readme)
        self.assertIn("python day29\\improve\\check_improve.py --approach plain", readme)
        self.assertNotIn("\u2014", readme)
        self.assertNotIn("\u2013", readme)


class CliTests(unittest.TestCase):
    def test_list_and_unknown_approach_do_not_need_ollama(self) -> None:
        from io import StringIO
        from contextlib import redirect_stdout

        buffer = StringIO()
        with redirect_stdout(buffer):
            code = main(["--list"])
        self.assertEqual(code, 0)
        self.assertIn("retry-refuse", buffer.getvalue())
        self.assertIn("qwen2.5:7b-instruct-q3_K_M", buffer.getvalue())
        buffer = StringIO()
        with redirect_stdout(buffer):
            code = main(["--approach", "нет-такого"])
        self.assertEqual(code, 2)
        self.assertIn("Неизвестный подход", buffer.getvalue())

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
            self.assertIn("Ollama не отвечает", buffer.getvalue())
            self.assertIn("Живой прогон не записан", buffer.getvalue())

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
            self.assertIn("пока не известно", report.read_text(encoding="utf-8"))


class MetricsImportTests(unittest.TestCase):
    def test_chat_imports_metrics_after_the_bridge_returns(self) -> None:
        import sys

        day = load_day29()
        self.assertNotIn(str(paths.DAY29), sys.path)
        self.assertIs(sys.modules.get("metrics"), day["metrics"])
        # Так падал живой `python check_improve.py --approach plain`:
        # metrics уже вынули из sys.modules, а day29 нет в sys.path.
        sys.modules.pop("metrics", None)
        folded = day["chat"].fold_stream_objects(
            [(1.25, {"message": {"content": "ответ"}, "done": True})]
        )
        self.assertEqual(folded["content"], "ответ")
        self.assertEqual(folded["ttft_sec"], 1.25)
        sys.modules.pop("metrics", None)

        def pull():
            from metrics import tokens_per_second

            return tokens_per_second(3, 1_000_000_000)

        self.assertEqual(pull(), 3.0)
        self.assertIs(sys.modules["metrics"], day["metrics"])
        import settings

        self.assertTrue(hasattr(settings, "APPROACHES"))
        self.assertFalse(hasattr(settings, "VARIANTS"))


if __name__ == "__main__":
    unittest.main()
