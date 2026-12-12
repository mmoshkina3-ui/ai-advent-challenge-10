"""Проверки дня 30 без живой модели и без внешней сети.

Запуск из каталога day30: python -m unittest test_day30.py
"""

from __future__ import annotations

import io
import json
import unittest
import urllib.error
import urllib.request

from app import build_state, page_leak, serve_in_thread
from check_key import SENTINEL, StubLocal, scan
from clients import CloudClient, Generation, LocalClient, scrub
from cost import cost_usd, estimate_cost_usd, summarize_rows
from guard import leak_in_json, leak_places
from hybrid import HybridEngine
from policy import MODE_OFFLINE, MODE_ONLINE, banner, decide
from prompts import SYSTEM, build_messages
from questions import catalog, offline_catalog
from report import pending_offline, pending_runs, render, render_offline
from settings import COMPLEX_MIN_SCORE, LONG_CHARS, PRICE_HIT, PRICE_MISS, PRICE_OUT
from verify import quote_in_text, verify


def js(answer: str, *, unknown: bool = False, sources: list | None = None, quotes: list | None = None) -> str:
    return json.dumps(
        {
            "answer": answer,
            "unknown": unknown,
            "sources": sources or [],
            "quotes": quotes or [],
        },
        ensure_ascii=False,
    )


class Scripted:
    def __init__(self, answers: list[str], backend: str = "ollama") -> None:
        self.answers = list(answers)
        self.calls = 0
        self.backend = backend

    def complete(self, messages: list[dict[str, str]]) -> Generation:
        self.calls += 1
        content = self.answers.pop(0) if self.answers else ""
        usage = None
        sent = False
        if self.backend == "deepseek":
            sent = True
            usage = {
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "prompt_cache_hit_tokens": 0,
                "prompt_cache_miss_tokens": 100,
            }
        return Generation(
            content=content,
            backend=self.backend,
            eval_count=8,
            done_reason="stop",
            usage=usage,
            sent=sent,
            model="stub",
        )


def engine(local: Scripted, cloud: Scripted | None, *, online: bool = True, key: bool = True) -> HybridEngine:
    return HybridEngine(
        local,
        cloud,
        network_up=online,
        key_loaded=key and cloud is not None,
        secret=SENTINEL if key else "",
    )


class PolicyTests(unittest.TestCase):
    def test_catalog_has_twenty_questions(self) -> None:
        items = catalog()
        self.assertEqual(len(items), 20)
        self.assertEqual(len({item["id"] for item in items}), 20)
        buckets = {}
        for item in items:
            buckets[item["bucket"]] = buckets.get(item["bucket"], 0) + 1
        self.assertEqual(buckets, {"simple": 8, "complex": 4, "long": 4, "private": 4})

    def test_rule_matches_buckets_online_and_offline(self) -> None:
        for spec in catalog():
            online = decide(spec["text"], network_up=True)
            offline = decide(spec["text"], network_up=False)
            self.assertFalse(offline.cloud_allowed, spec["id"])
            if spec["bucket"] == "private":
                self.assertEqual(online.plan, "local_only", spec["id"])
                self.assertEqual(online.reason, "private", spec["id"])
                self.assertTrue(online.private_hits, spec["id"])
                self.assertFalse(online.would_prefer_cloud, spec["id"])
                self.assertEqual(offline.reason, "private", spec["id"])
            elif spec["bucket"] == "long":
                self.assertGreaterEqual(len(spec["text"]), LONG_CHARS, spec["id"])
                self.assertEqual(online.plan, "cloud_direct", spec["id"])
                self.assertEqual(online.reason, "long", spec["id"])
                self.assertTrue(online.would_prefer_cloud, spec["id"])
                self.assertEqual(offline.plan, "local_only_offline", spec["id"])
                self.assertNotIn("?", spec["document"])
            elif spec["bucket"] == "complex":
                self.assertLess(len(spec["text"]), LONG_CHARS, spec["id"])
                self.assertGreaterEqual(online.complexity_score, COMPLEX_MIN_SCORE, spec["id"])
                self.assertEqual(online.plan, "cloud_direct", spec["id"])
                self.assertEqual(online.reason, "complex", spec["id"])
                self.assertEqual(offline.plan, "local_only_offline", spec["id"])
            else:
                self.assertEqual(online.plan, "local_then_cloud", spec["id"])
                self.assertEqual(online.reason, "simple", spec["id"])
                self.assertFalse(online.private, spec["id"])
                self.assertFalse(online.long, spec["id"])
                self.assertFalse(online.complex, spec["id"])
                self.assertEqual(offline.plan, "local_only_offline", spec["id"])

    def test_private_beats_long_and_complex(self) -> None:
        text = "паспорт 4512 123456. Сравни документы? И почему? " + ("абзац журнала. " * 400)
        decision = decide(text, network_up=True)
        self.assertGreaterEqual(len(text), LONG_CHARS)
        self.assertEqual(decision.plan, "local_only")
        self.assertFalse(decision.cloud_allowed)
        self.assertFalse(decision.would_prefer_cloud)

    def test_prompt_does_not_carry_the_route(self) -> None:
        self.assertNotIn("облак", SYSTEM.lower())
        self.assertNotIn("локальн", SYSTEM.lower())
        messages = build_messages("Сколько будет 2 плюс 2?", "", math=True)
        blob = "\n".join(item["content"] for item in messages).lower()
        self.assertNotIn("cloud_direct", blob)
        self.assertNotIn("сразу в облако", blob)
        self.assertNotIn("локальную модель", blob)

    def test_banners(self) -> None:
        self.assertIn("онлайн", banner(network_up=True, key_loaded=True).lower())
        self.assertEqual(banner(network_up=False, key_loaded=True), MODE_OFFLINE)
        self.assertIn("офлайн", MODE_OFFLINE.lower())
        self.assertIn("онлайн", MODE_ONLINE.lower())
        self.assertIn("Ключ", banner(network_up=True, key_loaded=False))


class VerifyTests(unittest.TestCase):
    def test_math_number_and_empty_and_truncation(self) -> None:
        spec = {"expect": "number", "number": "391", "require_quotes": False}
        self.assertTrue(verify(js("Будет 391."), spec).ok)
        self.assertFalse(verify(js("1391"), spec).ok)
        self.assertFalse(verify(js(""), spec).ok)
        self.assertFalse(verify(js("391"), spec, done_reason="length").ok)
        self.assertFalse(verify("не json", spec).ok)

    def test_refusal_where_answer_should_exist(self) -> None:
        spec = {"expect": "answer", "must": ["ORCH-20-BRIEF"], "require_quotes": True}
        verdict = verify(js("Не знаю.", unknown=True), spec, [])
        self.assertFalse(verdict.ok)
        self.assertTrue(any("не знаю" in item for item in verdict.errors))

    def test_trap_refusal_passes_and_invention_fails(self) -> None:
        spec = {"expect": "refusal", "require_quotes": False}
        self.assertTrue(verify(js("Не знаю. В корпусе этого нет.", unknown=True), spec).ok)
        self.assertFalse(verify(js("Порт 8080."), spec).ok)

    def test_quote_must_be_verbatim(self) -> None:
        hit = {
            "chunk_id": "c1",
            "source": "day30/journal/l01-needle",
            "section": "журнал",
            "text": "Код события журнала: LOG-30-NEEDLE.",
        }
        spec = {"expect": "answer", "must": ["LOG-30-NEEDLE"], "require_quotes": True}
        good = js(
            "Код LOG-30-NEEDLE.",
            sources=[{"source": hit["source"], "section": "журнал", "chunk_id": "c1"}],
            quotes=[{"text": "Код события журнала: LOG-30-NEEDLE.", "chunk_id": "c1", "source": hit["source"]}],
        )
        bad = js(
            "Код LOG-30-NEEDLE.",
            quotes=[{"text": "код почти тот же", "chunk_id": "c1", "source": hit["source"]}],
        )
        self.assertTrue(verify(good, spec, [hit]).ok)
        self.assertFalse(verify(bad, spec, [hit]).ok)
        self.assertTrue(quote_in_text("Код события журнала: LOG-30-NEEDLE.", hit["text"]))
        self.assertFalse(quote_in_text("другая фраза", hit["text"]))


class RouteExecutionTests(unittest.TestCase):
    def test_simple_success_stays_local(self) -> None:
        local = Scripted([js("4")])
        cloud = Scripted([js("4")], backend="deepseek")
        row = engine(local, cloud).run(next(item for item in catalog() if item["id"] == "s03-add"))
        self.assertEqual(local.calls, 1)
        self.assertEqual(cloud.calls, 0)
        self.assertFalse(row["cloud_called"])
        self.assertTrue(row["verify_ok"])
        self.assertGreater(row["stayed_bytes"], 0)
        self.assertIn("Проверка пройдена", row["notice"])
        self.assertNotIn(SENTINEL, json.dumps(row, ensure_ascii=False))

    def test_simple_failure_goes_to_cloud(self) -> None:
        local = Scripted([js("не то")])
        cloud = Scripted([js("4")], backend="deepseek")
        row = engine(local, cloud).run(next(item for item in catalog() if item["id"] == "s03-add"))
        self.assertEqual(local.calls, 1)
        self.assertEqual(cloud.calls, 1)
        self.assertTrue(row["cloud_called"])
        self.assertEqual(row["used"], "cloud")
        self.assertEqual(row["stayed_bytes"], 0)
        self.assertIn("не прошла проверку", row["notice"])
        self.assertEqual(row["answer"], "4")
        self.assertIsNotNone(row["cloud_cost_usd"])

    def test_private_failure_never_calls_cloud(self) -> None:
        local = Scripted(["{}"])
        cloud = Scripted([js("45")], backend="deepseek")
        spec = next(item for item in catalog() if item["id"] == "p01-person")
        row = engine(local, cloud).run(spec)
        self.assertEqual(cloud.calls, 0)
        self.assertFalse(row["cloud_called"])
        self.assertIn("остался на устройстве", row["notice"])
        self.assertIn("не пройдена", row["notice"])
        self.assertGreater(row["stayed_bytes"], 0)

    def test_long_online_skips_local(self) -> None:
        spec = next(item for item in catalog() if item["id"] == "l01-needle")
        quote = "Код события журнала: LOG-30-NEEDLE."
        payload = js(
            "В журнале код LOG-30-NEEDLE.",
            sources=[{"source": "day30/journal/l01-needle", "section": "журнал", "chunk_id": "day30:l01-needle"}],
            quotes=[{"text": quote, "chunk_id": "day30:l01-needle", "source": "day30/journal/l01-needle"}],
        )
        local = Scripted([payload])
        cloud = Scripted([payload], backend="deepseek")
        row = engine(local, cloud).run(spec)
        self.assertEqual(local.calls, 0)
        self.assertEqual(cloud.calls, 1)
        self.assertEqual(row["plan"], "cloud_direct")
        self.assertTrue(row["verify_ok"])
        self.assertIn("сразу ушёл в облако", row["notice"])

    def test_offline_complex_explains_cloud_was_needed(self) -> None:
        spec = next(item for item in catalog() if item["id"] == "c02-three")
        local = Scripted([js("Не знаю.", unknown=True)])
        cloud = Scripted([js("ответ")], backend="deepseek")
        row = engine(local, cloud, online=False).run(spec, hits=[])
        self.assertEqual(cloud.calls, 0)
        self.assertEqual(local.calls, 1)
        self.assertIn("офлайн", row["user_visible"]["mode"])
        self.assertIn("офлайн", row["notice"].lower())
        self.assertIn("облако было бы нужно", row["notice"].lower())
        self.assertIn("только локальной моделью", row["user_visible"]["mode_text"].lower())

    def test_offline_simple_success_does_not_ask_for_cloud(self) -> None:
        local = Scripted([js("4")])
        cloud = Scripted([js("4")], backend="deepseek")
        spec = next(item for item in catalog() if item["id"] == "s03-add")
        row = engine(local, cloud, online=False).run(spec)
        self.assertEqual(cloud.calls, 0)
        self.assertIn("офлайн", row["notice"].lower())
        self.assertIn("не требовалось", row["notice"])
        self.assertNotIn("облако было бы нужно", row["notice"])

    def test_cloud_closed_falls_back_to_local(self) -> None:
        class Down:
            def complete(self, messages: list[dict[str, str]]) -> Generation:
                return Generation(content="", backend="deepseek", error="connection refused", sent=False)

        local = Scripted([js("4")])
        spec = next(item for item in catalog() if item["id"] == "c01-compare")
        row = engine(local, Down()).run(spec, hits=[])  # type: ignore[arg-type]
        self.assertEqual(local.calls, 1)
        self.assertFalse(row["cloud_called"])
        self.assertIn("не дошёл", row["notice"])


class CostTests(unittest.TestCase):
    def test_tariff_matches_day05_and_day08(self) -> None:
        self.assertAlmostEqual(cost_usd({"prompt_cache_hit_tokens": 1_000_000, "prompt_cache_miss_tokens": 0, "completion_tokens": 0, "prompt_tokens": 1_000_000}), PRICE_HIT * 1_000_000)
        self.assertAlmostEqual(PRICE_HIT * 1_000_000, 0.003)
        self.assertAlmostEqual(PRICE_MISS * 1_000_000, 0.15)
        self.assertAlmostEqual(PRICE_OUT * 1_000_000, 0.60)
        usage = {"prompt_tokens": 100, "prompt_cache_hit_tokens": 40, "prompt_cache_miss_tokens": 60, "completion_tokens": 10}
        self.assertAlmostEqual(cost_usd(usage), 40 * PRICE_HIT + 60 * PRICE_MISS + 10 * PRICE_OUT)

    def test_estimate_is_labeled_and_savings_are_only_the_local_part(self) -> None:
        estimate = estimate_cost_usd(4, None)
        self.assertEqual(estimate["kind"], "estimate")
        self.assertEqual(estimate["prompt_tokens"], 2)
        self.assertFalse(estimate["output_measured"])
        rows = [
            {"cloud_called": False, "local_called": True, "stayed_chars": 10, "stayed_bytes": 20, "cloud_cost_usd": None, "estimate_cost_usd": 0.5},
            {"cloud_called": True, "local_called": True, "stayed_chars": 0, "stayed_bytes": 0, "cloud_cost_usd": 1.25, "estimate_cost_usd": None},
        ]
        summary = summarize_rows(rows)
        self.assertEqual(summary["local_only"], 1)
        self.assertEqual(summary["cloud"], 1)
        self.assertEqual(summary["stayed_bytes"], 20)
        self.assertAlmostEqual(summary["actual_usd"], 1.25)
        self.assertAlmostEqual(summary["all_cloud_usd"], 1.75)
        self.assertAlmostEqual(summary["savings_usd"], 0.5)
        self.assertIsNone(cost_usd(None))
        self.assertIsNone(cost_usd({}))


class ReportTests(unittest.TestCase):
    def test_pending_report_has_no_measured_counts(self) -> None:
        text = render(pending_runs())
        self.assertIn("ещё не выполнен", text)
        self.assertIn("числа", text.lower())
        self.assertNotIn("Только локально", text)
        self.assertIn("day05/compare_models.py", text)
        self.assertIn("0.15", text)
        offline = render_offline(pending_offline())
        self.assertIn("ещё не выполнен", offline)
        self.assertNotIn("Вызовов облака: 0", offline)

    def test_done_report_uses_only_given_numbers(self) -> None:
        payload = {
            "status": "ok",
            "started_at": "2026-12-11T12:00:00+03:00",
            "ollama_version": "0.0-test",
            "model": "qwen2.5:3b",
            "cloud_model": "deepseek-flash",
            "summary": summarize_rows(
                [
                    {
                        "cloud_called": False,
                        "local_called": True,
                        "stayed_chars": 12,
                        "stayed_bytes": 24,
                        "cloud_cost_usd": None,
                        "estimate_cost_usd": 0.2,
                    }
                ]
            ),
            "rows": [
                {
                    "id": "s03-add",
                    "bucket": "simple",
                    "plan": "local_then_cloud",
                    "used": "local",
                    "verify_ok": True,
                    "cloud_called": False,
                    "stayed_chars": 12,
                    "answer": "4",
                    "verify_errors": [],
                    "estimate_cost_usd": 0.2,
                    "estimate_output_measured": True,
                    "cloud_cost_usd": None,
                    "user_visible": {"mode": "онлайн", "notice": "Проверка пройдена", "where": "локально", "check": "проверка пройдена"},
                }
            ],
        }
        text = render(payload)
        self.assertIn("s03-add", text)
        self.assertIn("12", text)
        self.assertIn("$0.20000000", text)


class KeyAndPageTests(unittest.TestCase):
    def test_page_and_http_hide_the_secret(self) -> None:
        self.assertEqual(page_leak(SENTINEL), [])
        self.assertEqual(scan(SENTINEL), [])
        cloud = Scripted([js("4")], backend="deepseek")
        state = build_state(
            secret=SENTINEL,
            offline_flag=False,
            probe=lambda: True,
            local=Scripted([js("4"), js("Не знаю.", unknown=True)]),
            cloud=cloud,
            retriever=None,
            corpus_note="тест",
            local_model="stub",
        )
        httpd, base = serve_in_thread(state, 0)
        try:
            page = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
            self.assertEqual(leak_places(page, SENTINEL), [])
            self.assertIn('id="mode"', page)
            self.assertIn("офлайн", page.lower())
            status = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read().decode("utf-8"))
            self.assertEqual(status["mode"], "online")
            self.assertIn("онлайн", status["mode_label"].lower())
            self.assertTrue(status["cloud_key_loaded"])
            self.assertEqual(leak_in_json(status, SENTINEL), [])
            urllib.request.urlopen(
                urllib.request.Request(
                    base + "/api/mode",
                    data=json.dumps({"offline": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                ),
                timeout=10,
            )
            status = json.loads(urllib.request.urlopen(base + "/api/status", timeout=10).read().decode("utf-8"))
            self.assertEqual(status["mode"], "offline")
            self.assertIn("офлайн", status["mode_label"].lower())
            request = urllib.request.Request(
                base + "/api/ask",
                data=json.dumps({"question": "Сколько будет 2 плюс 2?"}, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            answer = json.loads(urllib.request.urlopen(request, timeout=10).read().decode("utf-8"))
            self.assertEqual(leak_in_json(answer, SENTINEL), [])
            self.assertFalse(answer["cloud_called"])
            self.assertIn("офлайн", answer["user_visible"]["notice"].lower())
            self.assertIn("офлайн", answer["user_visible"]["mode_text"].lower())
            self.assertEqual(cloud.calls, 0)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_cloud_client_sends_key_only_in_header(self) -> None:
        seen = {}

        class Resp:
            def __enter__(self) -> "Resp":
                return self

            def __exit__(self, *args: object) -> bool:
                return False

            def read(self) -> bytes:
                body = {
                    "choices": [{"message": {"content": js("4" + SENTINEL)}, "finish_reason": "stop"}],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 2,
                        "prompt_cache_hit_tokens": 0,
                        "prompt_cache_miss_tokens": 10,
                    },
                }
                return json.dumps(body).encode("utf-8")

        def opener(request: urllib.request.Request, timeout: float = 0) -> Resp:
            seen["header"] = request.get_header("Authorization")
            seen["body"] = request.data.decode("utf-8")
            return Resp()

        client = CloudClient(SENTINEL, opener=opener)
        generated = client.complete([{"role": "user", "content": "2+2"}])
        self.assertEqual(seen["header"], f"Bearer {SENTINEL}")
        self.assertNotIn(SENTINEL, seen["body"])
        self.assertNotIn(SENTINEL, generated.content)
        self.assertIn("[ключ скрыт]", generated.content)
        self.assertNotIn("api_key", generated.public())
        self.assertEqual(scrub(f"Bearer {SENTINEL}", SENTINEL), "Bearer [ключ скрыт]")

    def test_local_client_falls_back_when_schema_is_rejected(self) -> None:
        formats: list[object] = []

        class Resp:
            def __enter__(self) -> "Resp":
                return self

            def __exit__(self, *args: object) -> bool:
                return False

            def read(self) -> bytes:
                return json.dumps({"message": {"content": js("4")}, "done_reason": "stop", "eval_count": 3}).encode("utf-8")

        def opener(request: urllib.request.Request, timeout: float = 0) -> Resp:
            payload = json.loads(request.data.decode("utf-8"))
            formats.append(payload["format"])
            if payload["format"] != "json":
                raise urllib.error.HTTPError(request.full_url, 400, "bad", hdrs=None, fp=io.BytesIO(b"schema"))
            return Resp()

        generated = LocalClient(opener=opener).complete([{"role": "user", "content": "2+2"}])
        self.assertEqual(formats[0]["type"], "object")
        self.assertEqual(formats[1], "json")
        self.assertEqual(generated.content, js("4"))
        self.assertEqual(generated.error, "")

    def test_stub_answer_used_by_key_check(self) -> None:
        generated = StubLocal().complete([])
        self.assertIn("4", generated.content)


class OfflineSetTests(unittest.TestCase):
    def test_closed_local_port_is_not_reachable(self) -> None:
        from clients import cloud_reachable

        self.assertFalse(cloud_reachable("127.0.0.1", 9, timeout=0.4))

    def test_offline_ids_cover_four_kinds(self) -> None:
        items = offline_catalog()
        self.assertEqual([item["id"] for item in items], ["s03-add", "c02-three", "l01-needle", "p01-person"])
        self.assertEqual([item["bucket"] for item in items], ["simple", "complex", "long", "private"])


if __name__ == "__main__":
    unittest.main()
