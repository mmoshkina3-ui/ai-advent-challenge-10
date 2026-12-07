"""Проверка замеров дня 26: python -m unittest test_measure.py

Живая модель не нужна и не скачивается. Разбираются готовые JSON, /proc-текст и локальная заглушка HTTP.
Если Ollama не запущена, сетевой тест к ней пропускается.
"""

from __future__ import annotations

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from bench import press_memory
from client import OllamaClient
from measure import (
    MemorySampler,
    context_honor,
    gpu_from_names,
    pagefile_swap_bytes,
    process_name_matches,
    SLOW_WALL_SECONDS,
    collect_hardware,
    context_boundary,
    context_length_from_show,
    looks_like_memory_error,
    matching_pids,
    model_disk_size,
    model_size_boundary,
    peak_rss,
    normalize_host,
    parse_cpuinfo,
    parse_generate_response,
    parse_go_duration,
    parse_meminfo,
    parse_ollama_verbose,
    parse_os_release,
    parse_proc_status,
    parse_vmstat_balloon,
    prompt_record,
    ps_size_for,
    same_model,
    sum_rss,
    tokens_per_second,
)
from prompts import NEEDLE, build_long_prompt, chars_for_tokens, needle_hit
from report import render_report


def sample_runs() -> dict:
    return {
        "day": 26,
        "started_at": "2026-12-07T15:00:00+03:00",
        "finished_at": "2026-12-07T15:40:00+03:00",
        "stack": {
            "name": "ollama",
            "version": "0.0.0-test",
            "host": "http://127.0.0.1:11434",
            "cli_version": "ollama version is 0.0.0-test",
        },
        "hardware": {
            "cpu_model": "Test CPU",
            "cpu_count": 4,
            "mem_total_bytes": 16 * 1024 ** 3,
            "mem_available_bytes": 5 * 1024 ** 3,
            "swap_total_bytes": 0,
            "gpu_present": False,
            "os": "Ubuntu 24.04",
            "kernel": "6.12.0-test",
            "balloon": {"inflated_pages": 100, "inflated_bytes": 100 * 4096},
        },
        "prompts": [
            {"id": "short", "title": "Короткий факт", "complexity": "short", "text": "Столица?"},
            {"id": "reason", "title": "Короткое рассуждение", "complexity": "medium", "text": "Сколько?"},
            {"id": "long-gen", "title": "Длинный ответ", "complexity": "long_generation", "text": "Объясни."},
        ],
        "cli": {
            "status": "ok",
            "command": ["ollama", "run", "qwen2.5:0.5b", "Столица?", "--verbose"],
            "answer": "Париж",
            "wall_seconds": 1.25,
            "verbose": {"load_seconds": 0.8, "eval_tokens_per_second": 20.0, "eval_count": 2},
        },
        "models": [
            {
                "name": "qwen2.5:0.5b",
                "role": "small",
                "attempted": True,
                "loaded": True,
                "disk_size_bytes": 2 * 1024 ** 3,
                "parameter_size": "0.5B",
                "quantization": "Q4_K_M",
                "error": "",
                "runs": [
                    _run("short-cold", load=2.5, tps=12.5, wall=3.0, ctx=2048, status="ok"),
                    _run("short-warm", load=0.01, tps=12.5, wall=0.4, ctx=2048, status="ok"),
                    _run("reason", load=0.01, tps=11.0, wall=2.0, ctx=2048, status="ok", answer="Шаг 1. Итог: 11"),
                    _run("long-gen", load=0.01, tps=10.0, wall=8.0, ctx=2048, status="ok", answer="Веса это числа."),
                    _run(
                        "long-prompt",
                        load=0.02,
                        tps=9.0,
                        wall=4.0,
                        ctx=2048,
                        status="ok",
                        prompt_tokens=700,
                        prompt_tps=80.0,
                        prompt_ns=8_750_000_000,
                        answer="КВАНТОФОН",
                        needle=True,
                    ),
                    _run("ctx-512", load=1.0, tps=12.0, wall=1.2, ctx=512, status="ok", ladder=True),
                    _run(
                        "ctx-8192",
                        load=1.4,
                        tps=11.0,
                        wall=1.6,
                        ctx=8192,
                        status="error",
                        ladder=True,
                        error="model requires more system memory (9 GiB) than is available (4 GiB)",
                    ),
                ],
            },
            {
                "name": "qwen2.5:14b",
                "role": "huge",
                "attempted": True,
                "loaded": False,
                "disk_size_bytes": 9 * 1024 ** 3,
                "parameter_size": "14B",
                "quantization": "Q4_K_M",
                "error": "model requires more system memory (12 GiB) than is available (4 GiB)",
                "runs": [
                    _run(
                        "short-cold",
                        load=None,
                        tps=None,
                        wall=0.2,
                        ctx=2048,
                        status="error",
                        error="model requires more system memory (12 GiB) than is available (4 GiB)",
                    )
                ],
            },
        ],
    }


def _run(
    run_id: str,
    *,
    load,
    tps,
    wall,
    ctx: int,
    status: str,
    answer: str = "Париж",
    ladder: bool = False,
    error: str = "",
    prompt_tokens: int = 12,
    prompt_tps: float | None = 100.0,
    prompt_ns: int = 120_000_000,
    needle=None,
) -> dict:
    return {
        "id": run_id,
        "status": status,
        "error": error,
        "answer": answer,
        "note": "тест",
        "ladder": ladder,
        "num_ctx": ctx,
        "prompt_eval_count": prompt_tokens,
        "prompt_eval_duration_ns": prompt_ns,
        "prompt_tokens_per_second": prompt_tps,
        "eval_count": 4,
        "eval_tokens_per_second": tps,
        "load_seconds": load,
        "total_seconds": wall,
        "wall_seconds": wall,
        "peak_rss_bytes": 600 * 1024 ** 2,
        "ollama_ps_size_bytes": 500 * 1024 ** 2,
        "needle_hit": needle,
    }


class TimingParseTest(unittest.TestCase):
    def test_tokens_per_second(self):
        self.assertAlmostEqual(tokens_per_second(20, 2_000_000_000), 10.0)
        self.assertIsNone(tokens_per_second(0, 1_000_000_000))
        self.assertIsNone(tokens_per_second(10, 0))
        self.assertIsNone(tokens_per_second(None, 1_000_000_000))

    def test_parse_generate_response(self):
        parsed = parse_generate_response(
            {
                "response": "Париж",
                "done": True,
                "eval_count": 4,
                "eval_duration": 500_000_000,
                "prompt_eval_count": 10,
                "prompt_eval_duration": 1_000_000_000,
                "load_duration": 2_000_000_000,
                "total_duration": 3_500_000_000,
            }
        )
        self.assertEqual(parsed["answer"], "Париж")
        self.assertAlmostEqual(parsed["eval_tokens_per_second"], 8.0)
        self.assertAlmostEqual(parsed["prompt_tokens_per_second"], 10.0)
        self.assertAlmostEqual(parsed["load_seconds"], 2.0)
        self.assertAlmostEqual(parsed["total_seconds"], 3.5)
        self.assertEqual(parsed["error"], "")

    def test_missing_timings_stay_empty(self):
        parsed = parse_generate_response({"error": "model requires more system memory"})
        self.assertIsNone(parsed["eval_tokens_per_second"])
        self.assertIsNone(parsed["load_seconds"])
        self.assertEqual(parsed["answer"], "")

    def test_go_duration_and_verbose(self):
        self.assertAlmostEqual(parse_go_duration("800ms"), 0.8)
        self.assertAlmostEqual(parse_go_duration("1.5s"), 1.5)
        self.assertAlmostEqual(parse_go_duration("1m2.5s"), 62.5)
        self.assertIsNone(parse_go_duration("soon"))
        verbose = parse_ollama_verbose(
            "\n".join(
                [
                    "total duration:       1.5s",
                    "load duration:        800ms",
                    "prompt eval count:    12 token(s)",
                    "prompt eval duration: 100ms",
                    "prompt eval rate:     120.00 tokens/s",
                    "eval count:           4 token(s)",
                    "eval duration:        500ms",
                    "eval rate:            8.00 tokens/s",
                ]
            )
        )
        self.assertAlmostEqual(verbose["load_seconds"], 0.8)
        self.assertEqual(verbose["eval_count"], 4)
        self.assertAlmostEqual(verbose["eval_tokens_per_second"], 8.0)
        self.assertAlmostEqual(verbose["prompt_tokens_per_second"], 120.0)


class SystemParseTest(unittest.TestCase):
    def test_proc_status_and_meminfo(self):
        status = parse_proc_status("Name:\tollama\nVmRSS:\t  12345 kB\nVmHWM:\t  20000 kB\n")
        self.assertEqual(status["vm_rss_bytes"], 12345 * 1024)
        self.assertEqual(status["vm_hwm_bytes"], 20000 * 1024)
        memory = parse_meminfo("MemTotal:       1024 kB\nMemAvailable:    256 kB\nSwapTotal:         0 kB\n")
        self.assertEqual(memory["mem_total_bytes"], 1024 * 1024)
        self.assertEqual(memory["mem_available_bytes"], 256 * 1024)
        self.assertEqual(memory["swap_total_bytes"], 0)

    def test_cpu_os_balloon(self):
        cpu = parse_cpuinfo("processor\t: 0\nmodel name\t: Test CPU\ncpu MHz\t\t: 2400.0\nprocessor\t: 1\n")
        self.assertEqual(cpu["model"], "Test CPU")
        self.assertEqual(cpu["count"], 2)
        self.assertAlmostEqual(cpu["mhz"], 2400.0)
        system = parse_os_release('PRETTY_NAME="Ubuntu 24.04"\nVERSION_ID="24.04"\n')
        self.assertEqual(system["pretty_name"], "Ubuntu 24.04")
        balloon = parse_vmstat_balloon("balloon_inflate 10\nballoon_deflate 2\n")
        self.assertEqual(balloon["inflated_pages"], 8)
        self.assertEqual(balloon["inflated_bytes"], 8 * 4096)
        self.assertIsNone(parse_vmstat_balloon("nr_free_pages 1\n"))

    def test_collect_hardware_from_fixture_tree(self):
        root = Path(self.id().replace(".", "_"))
        # Каталог теста не нужен на диске: передаём временные пути.
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp) / "proc"
            proc.mkdir()
            (proc / "cpuinfo").write_text("processor : 0\nmodel name : Fixture CPU\n", encoding="utf-8")
            (proc / "meminfo").write_text("MemTotal: 2048 kB\nMemAvailable: 1024 kB\nSwapTotal: 0 kB\n", encoding="utf-8")
            (proc / "vmstat").write_text("balloon_inflate 4\nballoon_deflate 0\n", encoding="utf-8")
            release = Path(tmp) / "os-release"
            release.write_text('PRETTY_NAME="Fixture OS"\n', encoding="utf-8")
            hardware = collect_hardware(proc=proc, os_release=release, kernel="9.9.9", gpu_present=False)
        self.assertEqual(hardware["cpu_model"], "Fixture CPU")
        self.assertEqual(hardware["mem_total_bytes"], 2048 * 1024)
        self.assertEqual(hardware["os"], "Fixture OS")
        self.assertEqual(hardware["kernel"], "9.9.9")
        self.assertFalse(hardware["gpu_present"])
        self.assertEqual(hardware["balloon"]["inflated_bytes"], 4 * 4096)
        self.assertFalse(root.exists())

    def test_pid_rss_sum(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            for pid, rss in (("12", "1000"), ("13", "2000"), ("nope", None)):
                if rss is None:
                    (proc / pid).mkdir()
                    continue
                folder = proc / pid
                folder.mkdir()
                (folder / "comm").write_text("ollama\n", encoding="utf-8")
                (folder / "status").write_text(f"VmRSS:\t {rss} kB\n", encoding="utf-8")
            other = proc / "14"
            other.mkdir()
            (other / "comm").write_text("python3\n", encoding="utf-8")
            (other / "status").write_text("VmRSS:\t 9 kB\n", encoding="utf-8")
            runner = proc / "15"
            runner.mkdir()
            (runner / "comm").write_text("llama-server\n", encoding="utf-8")
            (runner / "status").write_text("VmRSS:\t 3000 kB\n", encoding="utf-8")
            pids = matching_pids(proc)
            self.assertEqual(pids, [12, 13, 15])
            self.assertEqual(sum_rss(proc, pids), (1000 + 2000 + 3000) * 1024)


class ModelMetaTest(unittest.TestCase):
    def test_same_model_and_sizes(self):
        self.assertTrue(same_model("qwen2.5:0.5b", "qwen2.5:0.5b"))
        self.assertFalse(same_model("qwen2.5:0.5b", "qwen2.5:7b"))
        tags = {"models": [{"name": "qwen2.5:0.5b", "size": 397000000}, {"name": "qwen2.5:7b", "size": 5}]}
        self.assertEqual(model_disk_size(tags, "qwen2.5:0.5b"), 397000000)
        self.assertIsNone(model_disk_size(tags, "missing:latest"))
        ps = {"models": [{"name": "qwen2.5:0.5b", "size": 800000000}]}
        self.assertEqual(ps_size_for(ps, "qwen2.5:0.5b"), 800000000)

    def test_context_length(self):
        body = {"model_info": {"qwen2.context_length": 32768, "qwen2.block_count": 24}}
        self.assertEqual(context_length_from_show(body), 32768)

    def test_prompt_record_keeps_short_and_trims_long(self):
        short = prompt_record("Париж")
        self.assertEqual(short["text"], "Париж")
        self.assertNotIn("head", short)
        long = prompt_record("а" * 800, limit=500)
        self.assertNotIn("text", long)
        self.assertEqual(len(long["head"]), 120)
        self.assertEqual(len(long["tail"]), 120)
        self.assertEqual(long["chars"], 800)
        self.assertEqual(prompt_record("Париж")["sha256"], short["sha256"])

    def test_memory_error_and_limits(self):
        self.assertTrue(looks_like_memory_error("model requires more system memory (8 GiB) than is available"))
        self.assertFalse(looks_like_memory_error("model 'qwen' not found"))
        rows = [
            {"id": "ctx-512", "ladder": True, "num_ctx": 512, "status": "ok", "wall_seconds": 1.0, "error": ""},
            {
                "id": "ctx-8192",
                "ladder": True,
                "num_ctx": 8192,
                "status": "error",
                "wall_seconds": 2.0,
                "error": "model requires more system memory",
                "note": "короткий запрос",
                "prompt_eval_count": 10,
            },
        ]
        found = context_boundary(rows)
        self.assertEqual(found["kind"], "failed")
        self.assertEqual(found["num_ctx"], 8192)
        self.assertTrue(found["memory"])
        slow = context_boundary(
            [
                {"id": "ctx-512", "ladder": True, "num_ctx": 512, "status": "ok", "wall_seconds": 2, "error": ""},
                {"id": "ctx-32768", "ladder": True, "num_ctx": 32768, "status": "ok", "wall_seconds": 150, "error": "", "note": "длинный"},
            ]
        )
        self.assertEqual(slow["kind"], "slow")
        self.assertGreaterEqual(slow["wall_seconds"], SLOW_WALL_SECONDS)
        self.assertIsNone(context_boundary([{"id": "short", "ladder": False, "status": "error", "wall_seconds": 999}]))
        capped = context_boundary(
            [
                {"id": "ctx-32768", "ladder": True, "num_ctx": 32768, "status": "ok", "wall_seconds": 1.2, "context_honored": True, "realized_num_ctx": 32768},
                {"id": "ctx-65536", "ladder": True, "num_ctx": 65536, "status": "ok", "wall_seconds": 0.03, "context_honored": False, "realized_num_ctx": 32768, "note": "короткий запрос"},
            ]
        )
        self.assertEqual(capped["kind"], "capped")
        self.assertEqual(capped["num_ctx"], 65536)
        self.assertEqual(capped["realized_num_ctx"], 32768)
        honored, note = context_honor(65536, 65536, 32768, 0.0, 0.03)
        self.assertFalse(honored)
        self.assertIn("32768", note)
        self.assertTrue(context_honor(32768, 32768, 32768, 1.0, 1.2)[0])

    def test_peak_rss_ignores_unapplied_context(self):
        model = {
            "runs": [
                {"id": "ctx-32768", "peak_rss_bytes": 100, "context_honored": True},
                {"id": "ctx-65536", "peak_rss_bytes": 101, "context_honored": False},
            ]
        }
        self.assertEqual(peak_rss(model), (100, "ctx-32768"))
        boundary = model_size_boundary(sample_runs()["models"])
        self.assertEqual(boundary["largest_ok_name"], "qwen2.5:0.5b")
        self.assertEqual(boundary["first_failure_name"], "qwen2.5:14b")
        self.assertTrue(boundary["first_failure_memory"])


class PromptTextTest(unittest.TestCase):
    def test_long_prompt_puts_needle_at_the_end(self):
        text = build_long_prompt(500)
        self.assertGreaterEqual(len(text), 500)
        self.assertIn(NEEDLE, text)
        self.assertLess(text.rfind(NEEDLE), len(text) - 10)
        self.assertTrue(text.strip().endswith("Ответь одним словом."))
        self.assertTrue(needle_hit("ответ: квантофон"))
        self.assertFalse(needle_hit("не знаю"))
        with self.assertRaises(ValueError):
            chars_for_tokens(0)


class HostTest(unittest.TestCase):
    def test_normalize_host(self):
        self.assertEqual(normalize_host("127.0.0.1:11434"), "http://127.0.0.1:11434")
        self.assertEqual(normalize_host("http://127.0.0.1:11434/"), "http://127.0.0.1:11434")


class FakeServerTest(unittest.TestCase):
    def test_generate_parses_timings_and_memory_error(self):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
                if payload.get("options", {}).get("num_ctx") == 999:
                    raw = json.dumps(
                        {"error": "model requires more system memory (8 GiB) than is available (1 GiB)"}
                    ).encode("utf-8")
                    self.send_response(500)
                else:
                    raw = json.dumps(
                        {
                            "response": "Париж",
                            "done": True,
                            "eval_count": 4,
                            "eval_duration": 500_000_000,
                            "prompt_eval_count": 10,
                            "prompt_eval_duration": 1_000_000_000,
                            "load_duration": 2_000_000_000,
                            "total_duration": 3_500_000_000,
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = OllamaClient(f"http://127.0.0.1:{server.server_address[1]}")
            ok = client.generate("qwen2.5:0.5b", "привет", num_ctx=512, num_predict=8, timeout=5)
            self.assertEqual(ok["status"], "ok")
            self.assertEqual(ok["answer"], "Париж")
            self.assertAlmostEqual(ok["eval_tokens_per_second"], 8.0)
            self.assertAlmostEqual(ok["load_seconds"], 2.0)
            failed = client.generate("qwen2.5:14b", "привет", num_ctx=999, num_predict=8, timeout=5)
            self.assertEqual(failed["status"], "error")
            self.assertTrue(looks_like_memory_error(failed["error"]))
            self.assertIsNone(failed["eval_tokens_per_second"])
        finally:
            server.shutdown()
            server.server_close()


class WindowsHelperTest(unittest.TestCase):
    def test_process_names(self):
        self.assertTrue(process_name_matches(r"C:\Users\me\AppData\Local\Programs\Ollama\ollama.exe"))
        self.assertTrue(process_name_matches(r"C:\Program Files\Ollama\Ollama App.exe"))
        self.assertTrue(process_name_matches(r"C:\Users\me\AppData\Local\Programs\Ollama\lib\ollama\llama-server.exe"))
        self.assertFalse(process_name_matches(r"C:\Windows\System32\python.exe"))

    def test_pagefile_is_commit_minus_ram(self):
        total = 16652894208
        swap = 27917287424
        self.assertEqual(pagefile_swap_bytes(total, total + swap), swap)
        self.assertEqual(pagefile_swap_bytes(total, total), 0)
        self.assertEqual(pagefile_swap_bytes(None, swap), 0)

    def test_gpu_names(self):
        intel = gpu_from_names(["Intel(R) Graphics"])
        self.assertFalse(intel["gpu_present"])
        self.assertEqual(intel["gpu_name"], "Intel(R) Graphics")
        nvidia = gpu_from_names(["NVIDIA GeForce RTX 4060", "Intel(R) Graphics"])
        self.assertTrue(nvidia["gpu_present"])
        self.assertEqual(gpu_from_names([])["gpu_name"], None)

    def test_explicit_proc_does_not_call_windows(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp) / "proc"
            proc.mkdir()
            release = Path(tmp) / "os-release"
            release.write_text('PRETTY_NAME="Fixture OS"\n', encoding="utf-8")
            hardware = collect_hardware(proc=proc, os_release=release, kernel="9.9.9", gpu_present=False)
        self.assertIsNone(hardware["mem_total_bytes"])
        self.assertEqual(hardware["kernel"], "9.9.9")
        self.assertIsNone(hardware["gpu_name"])


class PressureTest(unittest.TestCase):
    def test_small_allocation_is_recorded(self):
        result = press_memory(target_bytes=2 * 1024 * 1024, step_bytes=1024 * 1024, hold_seconds=0, pause_after=0)
        self.assertGreaterEqual(result["allocated_bytes"], 1024 * 1024)
        self.assertIn("mem_available_before_bytes", result)
        self.assertIn("balloon_before", result)
        self.assertEqual(result["error"], "")


class SamplerTest(unittest.TestCase):
    def test_peak_rss_and_min_available(self):
        state = {"rss": 10, "available": 100}

        sampler = MemorySampler(lambda: state["rss"], lambda: state["available"], interval=0.01)
        sampler.start()
        state["rss"] = 50
        state["available"] = 40
        time.sleep(0.06)
        result = sampler.stop()
        self.assertGreaterEqual(result["peak_rss_bytes"], 50)
        self.assertLessEqual(result["mem_available_min_bytes"], 40)
        self.assertGreaterEqual(result["samples"], 2)


class ReportTest(unittest.TestCase):
    def test_report_contains_measurements_and_no_em_dash(self):
        text = render_report(sample_runs())
        self.assertNotIn("\u2014", text)
        self.assertNotIn("\u2013", text)
        for heading in (
            "# День 26. Локальная языковая модель",
            "## Что установлено",
            "## Железо",
            "## Как вызвать модель",
            "## Три запроса разной сложности",
            "## Таблица замеров",
            "## Первый запуск и повторный",
            "## Короткий запрос и длинный",
            "## Где модель перестаёт работать",
        ):
            self.assertIn(heading, text)
        self.assertIn("2,00 ГиБ", text)
        self.assertIn("12,50", text)
        self.assertIn("more system memory", text)
        self.assertIn("8192", text)
        self.assertIn("qwen2.5:14b", text)
        self.assertIn("Париж", text)

    def test_timeout_is_not_an_allocation_crash(self):
        runs = sample_runs()
        runs["models"].append(
            {
                "name": "qwen2.5:32b",
                "role": "too_big",
                "attempted": True,
                "loaded": False,
                "disk_size_bytes": 19851349669,
                "parameter_size": "32.8B",
                "quantization": "Q4_K_M",
                "error": "timeout: timed out",
                "runs": [
                    {
                        "id": "short-cold",
                        "status": "timeout",
                        "error": "timeout: timed out",
                        "wall_seconds": 180.04423309999402,
                        "peak_rss_bytes": 8686628864,
                        "ladder": False,
                        "num_ctx": 2048,
                        "answer": "",
                    }
                ],
            }
        )
        text = render_report(runs)
        self.assertIn("таймаут", text)
        self.assertIn("180,04", text)
        self.assertIn("8,09 ГиБ", text)
        self.assertNotIn("выделении буфера", text)
        self.assertNotIn("умер", text)


class LiveServerTest(unittest.TestCase):
    def test_version_if_server_is_up(self):
        client = OllamaClient()
        try:
            code, body = client.version(timeout=2)
        except OSError:
            self.skipTest("ollama is not running")
        if code != 200:
            self.skipTest("ollama is not running")
        self.assertIn("version", body)
        self.assertTrue(str(body["version"]))


if __name__ == "__main__":
    unittest.main()
