"""Проверка мини-чата дня 25: python -m unittest test_chat.py

Живая модель, ключ и индекс дня 21 не нужны: чат и поиск подменяются заглушками.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agent import ChatAgent, format_sources, open_chat_agent, render_reply
from eval import evaluate_followup, goal_in_memory, goal_in_text, summarize_followups
from followup import (
    deterministic_restore,
    looks_incomplete,
    merge_exact_tokens,
    merge_history_tokens,
    parse_restore,
    restore_question,
)
from memory import TaskMemory, extract_constraints, extract_goal
from scenarios import get_scenarios, validate_scenario
from session import ChatSession


def sample_hit(**overrides: Any) -> dict[str, Any]:
    data = {
        "chunk_id": "fixed:articles/day19-pipeline.md:0003",
        "source": "articles/day19-pipeline.md",
        "title": "День 19. Композиция MCP-инструментов",
        "file": "day19-pipeline.md",
        "section": "Инструменты и остановка",
        "strategy": "fixed",
        "score": 0.62,
        "vector_score": 0.62,
        "lexical_score": None,
        "origins": ("vector",),
        "text": "search ищет в локальном корпусе и возвращает список документов. Ищет в локальном корпусе.",
        "preview": "search ищет в локальном корпусе и возвращает список документов.",
    }
    data.update(overrides)
    return data


class StubChat:
    def __init__(self, answers: list[str] | None = None) -> None:
        self.answers = list(answers or [])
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
        self.rewritten_query = None
        self.mode = "full"
        self.index_name = "fixed"
        self.k_before = 20
        self.k_after = 5
        self.score_threshold = 0.45
        self.hits = hits
        self.dropped = 0


class StubRetriever:
    def __init__(self, mapping: dict[str, list[Any]] | None = None, default: list[Any] | None = None) -> None:
        self.mapping = mapping or {}
        self.default = list(default or [])
        self.calls: list[dict[str, Any]] = []

    def retrieve(self, question: str, rewritten_query: str | None = None, mode: str | None = None) -> StubResult:
        self.calls.append({"question": question, "rewritten_query": rewritten_query, "mode": mode})
        hits = self.mapping.get(question, self.default)
        return StubResult(hits, question)


class FollowupTests(unittest.TestCase):
    def test_looks_incomplete(self) -> None:
        self.assertTrue(looks_incomplete("А как это настроить?"))
        self.assertTrue(looks_incomplete("а в проде так же?"))
        self.assertTrue(looks_incomplete("А какие id он нашёл в успешном поиске?"))
        self.assertFalse(looks_incomplete("Какая функция в pipeline.py считает результат поиска пустым?"))

    def test_parse_restore_keeps_tokens(self) -> None:
        raw = '{"standalone_question": "Что делает маркер пустого поиска?", "is_followup": true}'
        restored, flag = parse_restore(raw, "А что делает __empty__?")
        self.assertTrue(flag)
        self.assertIn("__empty__", restored)

    def test_deterministic_restore_uses_history(self) -> None:
        history = [
            {"role": "user", "content": "Какими маркерами включают сценарий пустого поиска?"},
            {"role": "assistant", "content": "Маркеры «пустой поиск» или __empty__."},
        ]
        restored = deterministic_restore("А что тогда происходит с остальными шагами цепочки?", history)
        self.assertIn("пустого поиска", restored)
        self.assertIn("остальными шагами", restored)

    def test_restore_with_stub_model(self) -> None:
        history = [{"role": "user", "content": "Как называется MCP-сервер дня 19 в живом прогоне?"}]
        restored = restore_question(
            "А какие id заметок он нашёл в успешном поиске?",
            history,
            lambda _messages: json.dumps(
                {
                    "standalone_question": "Какие id заметок нашёл MCP-сервер notes-pipeline в успешном поиске?",
                    "is_followup": True,
                },
                ensure_ascii=False,
            ),
        )
        self.assertTrue(restored.is_followup)
        self.assertEqual(restored.source, "model")
        self.assertIn("notes-pipeline", restored.restored)

    def test_restore_falls_back_when_model_repeats_incomplete(self) -> None:
        history = [{"role": "user", "content": "Какая функция в pipeline.py считает результат поиска пустым?"}]
        restored = restore_question(
            "А по каким условиям она это делает?",
            history,
            lambda _messages: '{"standalone_question": "А по каким условиям она это делает?", "is_followup": true}',
        )
        self.assertEqual(restored.source, "deterministic-fallback")
        self.assertIn("pipeline.py", restored.restored)

    def test_merge_exact_tokens(self) -> None:
        merged = merge_exact_tokens("Что делает __fail__?", "Что делает маркер сломанного источника?")
        self.assertIn("__fail__", merged)

    def test_merge_history_tokens(self) -> None:
        history = [
            {"role": "user", "content": "Какая функция в pipeline.py считает результат поиска пустым?"},
            {"role": "assistant", "content": "Это is_search_empty."},
        ]
        merged = merge_history_tokens(
            "А по каким условиям она это делает?",
            "По каким условиям функция считает поиск пустым?",
            history,
        )
        self.assertIn("is_search_empty", merged)
        self.assertIn("pipeline.py", merged)


class MemoryTests(unittest.TestCase):
    def test_extract_goal_and_constraint(self) -> None:
        text = (
            "Моя цель: разобраться, как устроен пайплайн MCP-инструментов дня 19 — "
            "порядок шагов, обработка пустого поиска и успешная цепочка. "
            "Ограничение: опирайся только на корпус дня 21 и ничего не выдумывай. "
            "С чего состоит этот пайплайн?"
        )
        goal = extract_goal(text)
        self.assertIn("пайплайн MCP-инструментов дня 19", goal)
        self.assertNotIn("Ограничение", goal)
        self.assertEqual(
            extract_constraints(text),
            ["опирайся только на корпус дня 21 и ничего не выдумывай"],
        )

    def test_goal_survives_later_turns(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "task.json"
            memory = TaskMemory(path=path)
            memory.apply_user_message(
                "Моя цель: выяснить, как устроен планировщик MCP-заданий дня 18. "
                "Ограничение: только факты из корпуса, без догадок. Опиши его."
            )
            self.assertTrue(memory.has_goal("выяснить, как устроен планировщик MCP-заданий дня 18"))
            memory.add_clarified("start_background", "планировщик уже запущен")
            memory.apply_user_message("А какой тип исключения при этом бросается?")
            memory.apply_user_message("Напомни цель этого диалога.")
            self.assertTrue(
                memory.has_goal(
                    "выяснить, как устроен планировщик MCP-заданий дня 18"
                )
            )
            loaded = TaskMemory.load(path)
            self.assertTrue(goal_in_memory(loaded, "выяснить, как устроен планировщик MCP-заданий дня 18"))
            self.assertEqual(loaded.constraints, ["только факты из корпуса, без догадок"])

    def test_conflict_replaces_clarified_and_keeps_goal(self) -> None:
        memory = TaskMemory()
        memory.set_goal("разобраться в пайплайне дня 19")
        memory.add_clarified("сервер", "временно unknown")
        memory.add_clarified("сервер", "notes-pipeline")
        self.assertEqual(memory.clarified[0]["value"], "notes-pipeline")
        self.assertEqual(memory.changes[-1]["old"], "временно unknown")
        self.assertTrue(memory.has_goal("разобраться в пайплайне дня 19"))

    def test_goal_in_final_answer(self) -> None:
        goal = "разобраться, как устроен пайплайн MCP-инструментов дня 19"
        self.assertTrue(goal_in_text("Цель диалога: разобраться, как устроен пайплайн MCP-инструментов дня 19.", goal))
        self.assertFalse(goal_in_text("Не знаю.", goal))


class SessionTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "chat.json"
            session = ChatSession(session_id="demo", path=path, index_name="fixed")
            session.memory.set_goal("разобраться в пайплайне дня 19")
            session.append({"role": "user", "content": "С чего состоит пайплайн?", "restored_question": "С чего состоит пайплайн?"})
            session.append({"role": "assistant", "content": "search → summarize → save_to_file", "sources": []})
            loaded = ChatSession.load(path)
            self.assertEqual(loaded.id, "demo")
            self.assertEqual(len(loaded.history), 2)
            self.assertTrue(loaded.memory.has_goal("разобраться в пайплайне дня 19"))


class RetrievalCompareTests(unittest.TestCase):
    def test_raw_miss_restored_hit(self) -> None:
        useful = sample_hit()
        junk = sample_hit(
            chunk_id="fixed:articles/day05-models.md:0001",
            source="articles/day05-models.md",
            text="Бесплатная модель google/gemma-4-31b-it:free",
        )
        spec = {
            "id": "s1-t03-first-tool",
            "source_doc": "articles/day19-pipeline.md",
            "evidence": ["search", "Ищет в локальном корпусе"],
        }
        scored = evaluate_followup(
            spec,
            original="А что делает первый из них?",
            restored="Что делает первый инструмент пайплайна search?",
            raw_hits=[junk],
            restored_hits=[useful],
            sources=[{"source": useful["source"], "section": useful["section"], "chunk_id": useful["chunk_id"]}],
            answer="Первый инструмент search ищет в локальном корпусе.",
            displayed_sources=True,
        )
        self.assertFalse(scored["chunk_found_raw"])
        self.assertTrue(scored["chunk_found_restored"])
        self.assertTrue(scored["has_sources"])
        summary = summarize_followups([scored])
        self.assertEqual(summary["chunk_found_raw"], 0)
        self.assertEqual(summary["chunk_found_restored"], 1)


class AgentTests(unittest.TestCase):
    def test_sources_always_printed(self) -> None:
        text = format_sources([], hits=[])
        self.assertIn("Источники", text)
        self.assertIn("нет", text.lower())
        hit = sample_hit()
        listed = format_sources([], hits=[hit])
        self.assertIn(hit["source"], listed)
        self.assertIn(hit["chunk_id"], listed)
        rendered = render_reply("Не знаю.", [], [], weak=True)
        self.assertIn("Источники", rendered)
        self.assertIn("контекст", rendered.lower())

    def test_handle_restores_and_keeps_goal(self) -> None:
        useful = sample_hit()
        retriever = StubRetriever(
            mapping={
                "А что делает первый из них?": [
                    sample_hit(
                        chunk_id="fixed:articles/day05-models.md:0001",
                        source="articles/day05-models.md",
                        text="Gemma 31B",
                    )
                ],
                "Что делает первый инструмент пайплайна дня 19 — search?": [useful],
            },
            default=[useful],
        )
        first_restore = json.dumps(
            {
                "standalone_question": "Какие три инструмента входят в цепочку пайплайна дня 19 и в каком порядке они вызываются?",
                "is_followup": False,
            },
            ensure_ascii=False,
        )
        first_answer = json.dumps(
            {
                "answer": "Порядок такой: search, summarize, save_to_file.",
                "sources": [
                    {
                        "source": useful["source"],
                        "section": useful["section"],
                        "chunk_id": useful["chunk_id"],
                    }
                ],
                "quotes": [],
            },
            ensure_ascii=False,
        )
        restore_answer = json.dumps(
            {
                "standalone_question": "Что делает первый инструмент пайплайна дня 19 — search?",
                "is_followup": True,
            },
            ensure_ascii=False,
        )
        grounded = json.dumps(
            {
                "answer": "Первый инструмент search ищет в локальном корпусе и возвращает список документов.",
                "sources": [
                    {
                        "source": useful["source"],
                        "section": useful["section"],
                        "chunk_id": useful["chunk_id"],
                    }
                ],
                "quotes": [{"text": "Ищет в локальном корпусе", "chunk_id": useful["chunk_id"], "source": useful["source"]}],
            },
            ensure_ascii=False,
        )
        with tempfile.TemporaryDirectory() as folder:
            session = ChatSession(path=Path(folder) / "s.json", index_name="fixed")
            chat = StubChat([first_restore, first_answer, restore_answer, grounded])
            agent = ChatAgent(chat, retriever=retriever, session=session)
            first = agent.handle(
                "Моя цель: разобраться, как устроен пайплайн MCP-инструментов дня 19. "
                "Какие три инструмента входят в цепочку и в каком порядке они вызываются?"
            )
            self.assertTrue(agent.memory.has_goal("разобраться, как устроен пайплайн MCP-инструментов дня 19"))
            self.assertIn("SECRET", json.dumps(chat.last_payload))
            self.assertNotIn("SECRET", json.dumps(first.get("request_body") or {}))
            follow = agent.handle("А что делает первый из них?")
            self.assertTrue(follow["is_followup"])
            self.assertIn("search", follow["restored_question"])
            self.assertTrue(follow["has_sources"])
            self.assertIn("articles/day19-pipeline.md", follow["reply"])
            queries = [item["question"] for item in retriever.calls]
            self.assertIn("А что делает первый из них?", queries)
            self.assertIn(follow["restored_question"], queries)
            self.assertTrue(agent.memory.has_goal("разобраться, как устроен пайплайн MCP-инструментов дня 19"))
            # цель не потеряна и после «позднего» хода
            late_restore = json.dumps(
                {"standalone_question": "Напомни цель этого диалога.", "is_followup": False},
                ensure_ascii=False,
            )
            late_answer = json.dumps(
                {
                    "answer": "Цель: разобраться, как устроен пайплайн MCP-инструментов дня 19.",
                    "sources": [],
                    "quotes": [],
                },
                ensure_ascii=False,
            )
            chat.answers.extend([late_restore, late_answer])
            late = agent.handle("Напомни цель этого диалога.")
            self.assertTrue(goal_in_memory(agent.memory, "разобраться, как устроен пайплайн MCP-инструментов дня 19"))
            self.assertTrue(goal_in_text(late["answer"], "разобраться, как устроен пайплайн MCP-инструментов дня 19"))
            self.assertIn("Источники", late["reply"])

    def test_open_chat_agent_with_stubs(self) -> None:
        retriever = StubRetriever(default=[sample_hit()])
        chat = StubChat(
            [
                '{"standalone_question": "Что такое search?", "is_followup": false}',
                '{"answer": "search ищет в локальном корпусе.", "sources": [{"source": "articles/day19-pipeline.md", "section": "Инструменты", "chunk_id": "c1"}], "quotes": []}',
            ]
        )
        agent = open_chat_agent(strategy="fixed", retriever=retriever, chat=chat)
        payload = agent.handle("Что делает search?")
        self.assertEqual(payload["index"], "fixed")
        self.assertTrue(payload["has_sources"])


class ScenarioTests(unittest.TestCase):
    def test_two_scenarios_shape(self) -> None:
        scenarios = get_scenarios()
        self.assertEqual(len(scenarios), 2)
        total_followups = 0
        for item in scenarios:
            validate_scenario(item)
            self.assertTrue(10 <= len(item["turns"]) <= 15)
            followups = [turn for turn in item["turns"] if turn["followup"]]
            self.assertEqual(len(followups), 5)
            total_followups += len(followups)
            self.assertTrue(item["goal"])
            self.assertTrue(item["turns"][-1]["recall_goal"])
        self.assertEqual(total_followups, 10)


if __name__ == "__main__":
    unittest.main()
