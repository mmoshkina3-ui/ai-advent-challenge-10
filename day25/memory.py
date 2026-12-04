"""Память задачи дня 25: цель, ограничения, что уже уточнено.

Идея и интерфейс как в неделе 3, без правки тех папок:
- день 13: цель живёт отдельно от диалога и пишется на диск (task.json);
- день 14: инварианты применяет код, а не модель;
- день 15: конфликт заменяет значение (было → стало), в промпт идут
  только актуальные факты, устаревшие в блок памяти не попадают.

Ключи свои (цель / ограничения / уточнено), потому что MemoryStore дня 15
завязан на учебный проект про релиз оплаты и его нельзя переиспользовать
как есть. Применение правил — только код.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from clock import now_moscow

GOAL_PREFIXES = (
    "моя цель:",
    "цель диалога:",
    "цель задачи:",
    "цель:",
    "задача:",
)
CONSTRAINT_PREFIXES = (
    "ограничение:",
    "ограничения:",
    "нельзя:",
    "только:",
)


def normalize_goal(text: str) -> str:
    value = re.sub(r"\s+", " ", (text or "").strip().strip("«»\"'"))
    return value.rstrip(".")


def _strip_prefix(text: str, prefixes: tuple[str, ...]) -> str | None:
    lowered = text.lower()
    for prefix in prefixes:
        if lowered.startswith(prefix):
            return text[len(prefix) :].strip().strip("«»\"'")
    return None


def _cut_after_label(text: str, stop_labels: tuple[str, ...]) -> str:
    value = (text or "").strip()
    lowered = value.lower()
    cut = len(value)
    for label in stop_labels:
        index = lowered.find(label)
        if index != -1:
            cut = min(cut, index)
    value = value[:cut].strip()
    # Отбрасываем хвостовой вопрос после законченного предложения.
    match = re.search(r"([.!?])\s+(?=[^.!?]*\?)\s*", value)
    if match:
        value = value[: match.end(1)].strip()
    return value.rstrip(" .")


def extract_goal(text: str) -> str:
    match = re.search(
        r"(?:моя цель|цель диалога|цель задачи|цель)\s*[:—-]\s*(.+)",
        text or "",
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return ""
    return _cut_after_label(match.group(1), ("ограничение:", "ограничения:"))


def extract_constraints(text: str) -> list[str]:
    found: list[str] = []
    match = re.search(
        r"ограничен(?:ие|ия)\s*[:—-]\s*(.+)",
        text or "",
        flags=re.IGNORECASE | re.DOTALL,
    )
    if match:
        value = _cut_after_label(
            match.group(1),
            ("моя цель:", "цель диалога:", "цель задачи:", "цель:"),
        )
        stop = re.search(r"[.!?]", value)
        if stop and stop.end() < len(value):
            value = value[: stop.start()].strip()
        if value:
            found.append(value)
    return found


@dataclass
class TaskMemory:
    """Рабочая память одной задачи диалога. Цель не сбрасывается по ходу сессии."""

    goal: str = ""
    constraints: list[str] = field(default_factory=list)
    clarified: list[dict[str, str]] = field(default_factory=list)
    changes: list[dict[str, Any]] = field(default_factory=list)
    path: Path | None = None

    def has_goal(self, expected: str = "") -> bool:
        if not self.goal.strip():
            return False
        if not expected.strip():
            return True
        return normalize_goal(expected) in normalize_goal(self.goal) or normalize_goal(
            self.goal
        ) in normalize_goal(expected)

    def set_goal(self, goal: str, *, when: str | None = None) -> dict[str, Any]:
        value = normalize_goal(goal)
        if not value:
            return {"action": "empty", "key": "цель"}
        stamp = when or now_moscow()
        if self.goal and normalize_goal(self.goal) == value:
            return {"action": "unchanged", "key": "цель", "value": self.goal}
        old = self.goal
        if old:
            self.changes.append({"time": stamp, "key": "цель", "old": old, "new": value})
            action = "replaced"
        else:
            action = "set"
        self.goal = value
        self._write()
        return {"action": action, "key": "цель", "value": value, "old": old or None}

    def add_constraint(self, text: str, *, when: str | None = None) -> dict[str, Any]:
        value = normalize_goal(text)
        if not value:
            return {"action": "empty", "key": "ограничение"}
        stamp = when or now_moscow()
        for item in self.constraints:
            if normalize_goal(item) == value:
                return {"action": "unchanged", "key": "ограничение", "value": item}
        self.constraints.append(value)
        self._write()
        return {"action": "appended", "key": "ограничение", "value": value, "time": stamp}

    def add_clarified(self, topic: str, value: str, *, when: str | None = None) -> dict[str, Any]:
        topic_text = normalize_goal(topic)
        value_text = (value or "").strip()
        if not topic_text or not value_text:
            return {"action": "empty", "key": "уточнено"}
        stamp = when or now_moscow()
        for item in self.clarified:
            if normalize_goal(item.get("topic") or "") == topic_text:
                old = item.get("value") or ""
                if old == value_text:
                    return {"action": "unchanged", "key": "уточнено", "topic": topic_text}
                self.changes.append(
                    {
                        "time": stamp,
                        "key": "уточнено",
                        "topic": topic_text,
                        "old": old,
                        "new": value_text,
                    }
                )
                item["value"] = value_text
                item["time"] = stamp
                self._write()
                return {"action": "replaced", "key": "уточнено", "topic": topic_text, "value": value_text}
        self.clarified.append({"topic": topic_text, "value": value_text, "time": stamp})
        self._write()
        return {"action": "appended", "key": "уточнено", "topic": topic_text, "value": value_text}

    def apply_user_message(self, text: str) -> list[dict[str, Any]]:
        applied: list[dict[str, Any]] = []
        goal = extract_goal(text)
        if goal:
            applied.append(self.set_goal(goal))
        for item in extract_constraints(text):
            applied.append(self.add_constraint(item))
        return applied

    def prompt_block(self) -> str:
        lines = [
            "Актуальная память задачи (её ведёт код, как в неделе 3):",
            f"- цель: {self.goal or '(ещё не задана)'}",
        ]
        if self.constraints:
            lines.append("- ограничения:")
            lines.extend(f"  - {item}" for item in self.constraints)
        else:
            lines.append("- ограничения: (пока нет)")
        if self.clarified:
            lines.append("- уже уточнено:")
            for item in self.clarified:
                lines.append(f"  - {item['topic']}: {item['value']}")
        else:
            lines.append("- уже уточнено: (пока ничего)")
        return "\n".join(lines)

    def snapshot(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "constraints": list(self.constraints),
            "clarified": [dict(item) for item in self.clarified],
            "changes": [dict(item) for item in self.changes],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None, path: Path | None = None) -> "TaskMemory":
        payload = data or {}
        memory = cls(path=path)
        memory.goal = str(payload.get("goal") or "")
        memory.constraints = [str(item) for item in payload.get("constraints") or []]
        memory.clarified = [dict(item) for item in payload.get("clarified") or []]
        memory.changes = [dict(item) for item in payload.get("changes") or []]
        return memory

    def save(self, path: Path | None = None) -> None:
        target = path or self.path
        if target is None:
            return
        self.path = target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(self.snapshot(), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "TaskMemory":
        if not path.exists():
            return cls(path=path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls.from_dict(data, path=path)

    def _write(self) -> None:
        if self.path is not None:
            self.save(self.path)
