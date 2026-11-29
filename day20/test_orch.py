"""Проверка оркестрации MCP дня 20: python -m unittest test_orch.py

Сеть и ключ модели не нужны. Маршрутизация, коллизии и отказ проверяются
на подменных соединениях; живые stdio-тесты поднимают свои серверы и filesystem.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from agent import Agent, looks_invented, safe_answer
from registry import (
    BRIEF_TOKEN,
    MISSING_COMMAND,
    Registry,
    Route,
    SERVER_FILES,
    SERVER_METRICS,
    SERVER_NOTES,
    ServerSpec,
    UNAVAILABLE_MARK,
    default_specs,
    ensure_brief,
    is_unavailable,
    seed_metrics,
    split_name,
    unique_name,
    unavailable_message,
)


class FakeTool:
    def __init__(self, name: str, description: str = "", properties: dict | None = None) -> None:
        self.name = name
        self.description = description or name
        self.input_schema = {"type": "object", "properties": properties or {"path": {"type": "string"}}}


class FakeConnection:
    def __init__(self, name: str, tools: list[str], kind: str = "own", title: str | None = None) -> None:
        self.name = name
        self.kind = kind
        self.title = title or name
        self.command = "fake"
        self.args: list[str] = []
        self.connected = True
        self.error: str | None = None
        self.server_name = name
        self.tools = [FakeTool(item) for item in tools]
        self.calls: list[tuple[str, dict]] = []
        self.responses: dict[str, str] = {}

    def call_tool(self, name: str, arguments: dict) -> str:
        self.calls.append((name, arguments))
        if name in self.responses:
            return self.responses[name]
        return json.dumps({"server": self.name, "tool": name, "arguments": arguments}, ensure_ascii=False)

    def close(self) -> None:
        self.connected = False

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "kind": self.kind,
            "connected": self.connected,
            "server": self.server_name,
            "command": self.command,
            "args": self.args,
            "error": self.error,
            "tools": [{"name": tool.name, "exposed": unique_name(self.name, tool.name), "description": tool.description}],
        }


def make_registry(connected: dict[str, list[str]] | None = None, down: list[str] | None = None) -> Registry:
    mapping = connected or {
        SERVER_FILES: ["read_text_file", "list_directory", "write_file"],
        SERVER_METRICS: ["collect_metrics", "save_sample", "read_period"],
        SERVER_NOTES: ["search", "summarize", "save_to_file", "read_text_file"],
    }
    down_set = set(down or [])
    specs = [
        ServerSpec(name=name, kind="foreign" if name == SERVER_FILES else "own", title=name, command="fake", args=[])
        for name in (SERVER_FILES, SERVER_METRICS, SERVER_NOTES)
        if name in mapping or name in down_set
    ]
    if not specs:
        specs = [ServerSpec(name=name, kind="own", title=name, command="fake", args=[]) for name in mapping]
    registry = Registry(specs=specs)
    for spec in specs:
        if spec.name in down_set:
            conn = FakeConnection(spec.name, [])
            conn.connected = False
            conn.error = f"нет исполняемого файла {MISSING_COMMAND}"
            conn.tools = []
            registry.connections[spec.name] = conn
            continue
        registry.connections[spec.name] = FakeConnection(spec.name, mapping[spec.name], kind=spec.kind, title=spec.title)
    registry._rebuild_catalog()
    registry._started = True
    return registry


class NamingTest(unittest.TestCase):
    def test_unique_and_split(self) -> None:
        exposed = unique_name("files", "read_text_file")
        self.assertEqual(exposed, "files__read_text_file")
        self.assertEqual(split_name(exposed), ("files", "read_text_file"))


class CatalogTest(unittest.TestCase):
    def test_combined_list_from_three_servers(self) -> None:
        registry = make_registry()
        names = [item["function"]["name"] for item in registry.tools]
        self.assertIn("files__read_text_file", names)
        self.assertIn("notes__read_text_file", names)
        self.assertIn("metrics__read_period", names)
        self.assertIn("notes__search", names)
        self.assertEqual(len({item.split("__", 1)[0] for item in names}), 3)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(registry.sources["files__read_text_file"], "files")
        self.assertEqual(registry.sources["notes__read_text_file"], "notes")


class RoutingTest(unittest.TestCase):
    def test_routing_sends_original_name(self) -> None:
        registry = make_registry()
        result = registry.call_tool("metrics__read_period", {"since": None})
        conn = registry.connections["metrics"]
        self.assertEqual(conn.calls, [("read_period", {"since": None})])
        self.assertIn("read_period", result)
        self.assertEqual(registry.last_calls[-1]["server"], "metrics")
        self.assertEqual(registry.last_calls[-1]["name"], "read_period")
        self.assertEqual(registry.last_calls[-1]["exposed"], "metrics__read_period")

    def test_name_collision_goes_to_different_connections(self) -> None:
        registry = make_registry()
        files_text = registry.call_tool("files__read_text_file", {"path": "/tmp/brief.txt"})
        notes_text = registry.call_tool("notes__read_text_file", {"path": "mcp.txt"})
        files_conn = registry.connections["files"]
        notes_conn = registry.connections["notes"]
        self.assertEqual(files_conn.calls, [("read_text_file", {"path": "/tmp/brief.txt"})])
        self.assertEqual(notes_conn.calls, [("read_text_file", {"path": "mcp.txt"})])
        self.assertIn('"server": "files"', files_text)
        self.assertIn('"server": "notes"', notes_text)
        originals = [item["name"] for item in registry.last_calls]
        self.assertEqual(originals, ["read_text_file", "read_text_file"])
        servers = [item["server"] for item in registry.last_calls]
        self.assertEqual(servers, ["files", "notes"])

    def test_ambiguous_bare_name_is_rejected(self) -> None:
        registry = make_registry()
        text = registry.call_tool("read_text_file", {"path": "x"})
        self.assertIn("нескольких серверах", text)
        self.assertEqual(registry.connections["files"].calls, [])
        self.assertEqual(registry.connections["notes"].calls, [])


class LifecycleTest(unittest.TestCase):
    def test_start_and_close_all_fakes(self) -> None:
        registry = make_registry()
        self.assertEqual(set(registry.connected_servers()), {"files", "metrics", "notes"})
        registry.close_all()
        self.assertEqual(registry.connected_servers(), [])
        for conn in registry.connections.values():
            self.assertFalse(conn.connected)

    def test_close_all_after_partial_failure(self) -> None:
        registry = make_registry(down=["files"])
        self.assertEqual(set(registry.connected_servers()), {"metrics", "notes"})
        self.assertEqual([item["name"] for item in registry.down_servers()], ["files"])
        registry.close_all()
        self.assertEqual(registry.connected_servers(), [])


class OutageTest(unittest.TestCase):
    def test_one_server_down_others_work(self) -> None:
        registry = make_registry(down=["files"])
        self.assertNotIn("files__read_text_file", registry.sources)
        self.assertIn("metrics__read_period", registry.sources)
        metrics = registry.call_tool("metrics__read_period", {})
        notes = registry.call_tool("notes__search", {"query": "MCP"})
        down = registry.call_tool("files__read_text_file", {"path": "/tmp/brief.txt"})
        self.assertIn("read_period", metrics)
        self.assertIn("search", notes)
        self.assertTrue(is_unavailable(down))
        self.assertIn(UNAVAILABLE_MARK, down)
        self.assertIn("files", down)
        self.assertEqual(registry.connections["files"].calls, [])

    def test_no_invented_result_on_outage(self) -> None:
        registry = make_registry(down=["files"])
        registry.call_tool("metrics__read_period", {})
        registry.call_tool("files__read_text_file", {"path": "brief.txt"})
        invented = f"В брифе написано: код {BRIEF_TOKEN}, всё прочитано."
        self.assertTrue(
            looks_invented(
                invented,
                down_servers=["files"],
                secret_tokens=[BRIEF_TOKEN],
                calls=registry.last_calls,
            )
        )
        honest = "Сервер files недоступен. Сводка метрик получена через read_period."
        self.assertFalse(
            looks_invented(
                honest,
                down_servers=["files"],
                secret_tokens=[BRIEF_TOKEN],
                calls=registry.last_calls,
            )
        )
        replaced = safe_answer(
            invented,
            down_servers=registry.down_servers(),
            calls=registry.last_calls,
            secret_tokens=[BRIEF_TOKEN],
        )
        self.assertNotIn(BRIEF_TOKEN, replaced)
        self.assertIn("files", replaced)
        self.assertIn("metrics", replaced)

    def test_dispatcher_error_reaches_agent(self) -> None:
        registry = make_registry(down=["files"])
        tools = list(registry.tools)
        sources = dict(registry.sources)
        # Оставляем маршрут к упавшему серверу, как если бы модель вызвала известное имя.
        agent = Agent("key", "deepseek-flash", registry, tools=tools, sources=sources | {"files__read_text_file": "files"})

        def fake_complete() -> dict:
            if not agent.calls:
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "c1",
                            "type": "function",
                            "function": {"name": "files__read_text_file", "arguments": json.dumps({"path": "brief.txt"})},
                        },
                        {
                            "id": "c2",
                            "type": "function",
                            "function": {"name": "metrics__read_period", "arguments": "{}"},
                        },
                    ],
                }
            return {
                "role": "assistant",
                "content": f"Прочитал brief.txt, код {BRIEF_TOKEN}. Метрики тоже есть.",
            }

        agent._complete = fake_complete  # type: ignore[method-assign]
        answer = agent.ask("прочитай бриф и метрики")
        self.assertTrue(any(item.get("unavailable") for item in agent.calls))
        self.assertTrue(any(item["name"] == "metrics__read_period" and item.get("ok") for item in agent.calls))
        self.assertNotIn(BRIEF_TOKEN, answer)
        self.assertIn("files", answer)
        self.assertTrue(agent.replaced)


class FlowTest(unittest.TestCase):
    def test_flow_uses_tools_from_different_servers(self) -> None:
        registry = make_registry()
        registry.connections["files"].responses["read_text_file"] = f"код {BRIEF_TOKEN}"
        registry.connections["metrics"].responses["read_period"] = json.dumps({"runs": 4, "events_total": 24, "events_last": 9})
        registry.connections["notes"].responses["search"] = json.dumps({"hits": [{"id": "mcp"}, {"id": "memory"}]})
        registry.connections["files"].responses["write_file"] = json.dumps({"ok": True, "path": "orch-report.txt"})
        tools = list(registry.tools)
        agent = Agent("key", "deepseek-flash", registry, tools=tools, sources=dict(registry.sources))
        plan = [
            ("files__read_text_file", {"path": "brief.txt"}),
            ("metrics__read_period", {}),
            ("notes__search", {"query": "MCP и память агента"}),
            ("files__write_file", {"path": "orch-report.txt", "content": "сводка"}),
        ]

        def fake_complete() -> dict:
            if len(agent.calls) < len(plan):
                name, arguments = plan[len(agent.calls)]
                return {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": f"c{len(agent.calls)+1}",
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
                        }
                    ],
                }
            return {
                "role": "assistant",
                "content": f"Бриф {BRIEF_TOKEN}, запусков 4, сумма событий 24, заметки mcp и memory, файл orch-report.txt.",
            }

        agent._complete = fake_complete  # type: ignore[method-assign]
        answer = agent.ask("собери сводку с трёх серверов")
        names = [item["name"] for item in agent.calls]
        servers = [item["server"] for item in agent.calls]
        originals = [item["original"] for item in agent.calls]
        self.assertEqual(names, [item[0] for item in plan])
        self.assertEqual(servers, ["files", "metrics", "notes", "files"])
        self.assertEqual(originals, ["read_text_file", "read_period", "search", "write_file"])
        self.assertEqual(set(servers), {"files", "metrics", "notes"})
        self.assertIn(BRIEF_TOKEN, answer)
        self.assertIn("24", answer)
        self.assertEqual(registry.connections["files"].calls[0][0], "read_text_file")
        self.assertEqual(registry.connections["metrics"].calls[0][0], "read_period")
        self.assertEqual(registry.connections["notes"].calls[0][0], "search")


class LiveOrchTest(unittest.TestCase):
    registry: Registry
    folder: tempfile.TemporaryDirectory[str]
    sandbox: Path
    db: Path
    out: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        cls.sandbox = root / "sandbox"
        cls.db = root / "metrics.db"
        cls.out = root / "out"
        cls.sandbox.mkdir()
        cls.out.mkdir()
        ensure_brief(cls.sandbox)
        seed_metrics(cls.db)
        specs = default_specs(metrics_db=cls.db, out_dir=cls.out, sandbox=cls.sandbox)
        cls.registry = Registry(specs=specs)
        cls.registry.start_all()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.registry.close_all()
        cls.folder.cleanup()

    def test_live_three_servers_start_and_catalog(self) -> None:
        connected = set(self.registry.connected_servers())
        self.assertEqual(connected, {"files", "metrics", "notes"})
        names = set(self.registry.sources)
        self.assertIn("files__read_text_file", names)
        self.assertIn("files__list_directory", names)
        self.assertIn("metrics__read_period", names)
        self.assertIn("notes__search", names)
        self.assertIn("notes__read_text_file", names)
        self.assertEqual(len(self.registry.down_servers()), 0)

    def test_live_collision_and_routing(self) -> None:
        brief = self.sandbox / "brief.txt"
        files_text = self.registry.call_tool("files__read_text_file", {"path": str(brief)})
        notes_text = self.registry.call_tool("notes__read_text_file", {"path": "mcp.txt"})
        self.assertIn(BRIEF_TOKEN, files_text)
        self.assertNotIn(BRIEF_TOKEN, notes_text)
        self.assertIn('"server": "notes"', notes_text)
        self.assertIn("mcp", notes_text.lower())
        self.assertEqual(self.registry.last_calls[-2]["server"], "files")
        self.assertEqual(self.registry.last_calls[-2]["name"], "read_text_file")
        self.assertEqual(self.registry.last_calls[-1]["server"], "notes")
        self.assertEqual(self.registry.last_calls[-1]["name"], "read_text_file")

    def test_live_flow_across_servers(self) -> None:
        brief = self.registry.call_tool("files__read_text_file", {"path": str(self.sandbox / "brief.txt")})
        period = self.registry.call_tool("metrics__read_period", {})
        found = self.registry.call_tool("notes__search", {"query": "MCP и память агента"})
        self.assertIn(BRIEF_TOKEN, brief)
        self.assertIn("24", period)
        self.assertIn('"runs": 4', period)
        self.assertIn("mcp", found.lower())
        servers = [item["server"] for item in self.registry.last_calls[-3:]]
        self.assertEqual(servers, ["files", "metrics", "notes"])

    def test_live_close_all_connections(self) -> None:
        # Проверяем close на отдельном реестре, чтобы не ломать остальные live-тесты.
        folder = Path(tempfile.mkdtemp())
        sandbox, db, out = folder / "sandbox", folder / "metrics.db", folder / "out"
        sandbox.mkdir()
        out.mkdir()
        ensure_brief(sandbox)
        seed_metrics(db)
        registry = Registry(specs=default_specs(metrics_db=db, out_dir=out, sandbox=sandbox))
        registry.start_all()
        self.assertEqual(set(registry.connected_servers()), {"files", "metrics", "notes"})
        registry.close_all()
        self.assertEqual(registry.connected_servers(), [])
        for conn in registry.connections.values():
            self.assertFalse(conn.connected)
            self.assertIsNone(getattr(conn, "_client", None))


class LiveOutageTest(unittest.TestCase):
    def test_live_files_down_others_work(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            sandbox, db, out = root / "sandbox", root / "metrics.db", root / "out"
            sandbox.mkdir()
            out.mkdir()
            ensure_brief(sandbox)
            seed = seed_metrics(db)
            registry = Registry(specs=default_specs(metrics_db=db, out_dir=out, sandbox=sandbox))
            try:
                registry.start_all(down=["files"])
                self.assertFalse(registry.connections["files"].connected)
                self.assertTrue(registry.connections["metrics"].connected)
                self.assertTrue(registry.connections["notes"].connected)
                period = registry.call_tool("metrics__read_period", {})
                found = registry.call_tool("notes__search", {"query": "MCP"})
                down = registry.call_tool("files__read_text_file", {"path": str(sandbox / "brief.txt")})
                self.assertIn(str(seed["summary"]["events_total"]), period)
                self.assertIn("mcp", found.lower())
                self.assertTrue(is_unavailable(down))
                self.assertNotIn(BRIEF_TOKEN, down)
                self.assertIn("files", down)
            finally:
                registry.close_all()
            self.assertEqual(registry.connected_servers(), [])


if __name__ == "__main__":
    unittest.main()
