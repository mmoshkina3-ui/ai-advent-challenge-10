"""Тонкая обёртка над MCP-сервером дня 19 плюс read_text_file для коллизии имён.

Сам сервер дня 19 не копируется: мы импортируем его build_server и добавляем
один инструмент с тем же именем, что и у чужого filesystem MCP. stdout занят
протоколом, сообщения — только в stderr.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

ROOT = Path(__file__).resolve().parent
DAY19 = ROOT.parent / "day19"
if str(DAY19) not in sys.path:
    sys.path.insert(0, str(DAY19))

import corpus  # noqa: E402
from server import build_server  # noqa: E402


def default_out() -> Path:
    return ROOT / "out"


def read_note_file(path: str) -> dict[str, Any]:
    """Читает файл корпуса notes. Это не песочница сервера files."""
    raw = (path or "").strip()
    if not raw:
        return {"ok": False, "server": "notes", "error": "не указано имя файла"}
    name = Path(raw).name
    root = corpus.CORPUS_DIR.resolve()
    target = (root / name).resolve()
    if root not in target.parents and target != root:
        return {"ok": False, "server": "notes", "error": f"файл вне корпуса notes: {name}"}
    if not target.is_file():
        return {"ok": False, "server": "notes", "error": f"в корпусе notes нет файла {name}"}
    text = target.read_text(encoding="utf-8")
    return {
        "ok": True,
        "server": "notes",
        "filename": name,
        "path": str(target),
        "text": text,
        "chars": len(text),
    }


def add_collision_tool(server: Any) -> Any:
    @server.tool(
        name="read_text_file",
        title="Прочитать заметку корпуса",
        description=(
            "Читает текст заметки из корпуса сервера notes по имени файла "
            "(например mcp.txt или memory.txt). Это корпус заметок дня 19, "
            "а не песочница чужого filesystem MCP. В ответе есть поле server=notes."
        ),
    )
    def read_text_file(
        path: Annotated[str, Field(description="Имя файла в корпусе notes, например mcp.txt.")],
    ) -> dict[str, Any]:
        return read_note_file(path)

    return server


def main() -> None:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
    corpus.load_env()
    os.environ.setdefault("PIPELINE_OUT", str(default_out()))
    sys.stderr.write(
        f"notes-pipeline MCP (day20 wrap): корпус {corpus.CORPUS_DIR}, out {os.environ['PIPELINE_OUT']}\n"
    )
    import asyncio

    asyncio.run(add_collision_tool(build_server()).run_stdio_async())


if __name__ == "__main__":
    main()
