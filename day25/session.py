"""Сессия мини-чата: история диалога и память задачи на диске."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from clock import now_moscow
from memory import TaskMemory
from settings import DEFAULT_INDEX
from support import sessions_dir

SCHEMA = 1


class ChatSession:
    """История и память одной беседы. Можно закрыть чат и открыть снова."""

    def __init__(
        self,
        session_id: str | None = None,
        *,
        path: Path | None = None,
        index_name: str = DEFAULT_INDEX,
        memory: TaskMemory | None = None,
    ) -> None:
        self.id = session_id or uuid.uuid4().hex[:12]
        self.path = path or (sessions_dir() / f"{self.id}.json")
        self.index_name = index_name
        self.created_at = now_moscow()
        self.updated_at = self.created_at
        self.history: list[dict[str, Any]] = []
        self.memory = memory or TaskMemory()
        if self.memory.path is None:
            self.memory.path = self.path.with_name(self.path.stem + ".memory.json")

    def append(self, turn: dict[str, Any]) -> None:
        self.history.append(dict(turn))
        self.updated_at = now_moscow()
        self.save()

    def user_turns(self) -> list[dict[str, Any]]:
        return [item for item in self.history if item.get("role") == "user"]

    def snapshot(self) -> dict[str, Any]:
        return {
            "schema": SCHEMA,
            "id": self.id,
            "index": self.index_name,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "history": list(self.history),
            "memory": self.memory.snapshot(),
        }

    def save(self, path: Path | None = None) -> Path:
        target = path or self.path
        self.path = target
        target.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = now_moscow()
        payload = self.snapshot()
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: Path) -> "ChatSession":
        data = json.loads(path.read_text(encoding="utf-8"))
        session = cls(
            session_id=str(data.get("id") or path.stem),
            path=path,
            index_name=str(data.get("index") or DEFAULT_INDEX),
            memory=TaskMemory.from_dict(data.get("memory") or {}),
        )
        session.created_at = str(data.get("created_at") or session.created_at)
        session.updated_at = str(data.get("updated_at") or session.updated_at)
        session.history = [dict(item) for item in data.get("history") or []]
        if session.memory.path is None:
            session.memory.path = path.with_name(path.stem + ".memory.json")
        return session

    @classmethod
    def open(
        cls,
        path: Path | None = None,
        *,
        session_id: str | None = None,
        index_name: str = DEFAULT_INDEX,
    ) -> "ChatSession":
        if path and path.exists():
            return cls.load(path)
        if session_id:
            location = path or (sessions_dir() / f"{session_id}.json")
            if location.exists():
                return cls.load(location)
            return cls(session_id=session_id, path=location, index_name=index_name)
        return cls(path=path, index_name=index_name)
