"""CLI мини-чата дня 25: история, RAG, источники и память задачи.

python chat.py
python chat.py --session sessions/demo.json
python chat.py --index structural
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import paths  # noqa: F401
from agent import open_chat_agent
from session import ChatSession
from settings import DEFAULT_INDEX, INDEX_NAMES
from support import resolve_index_name, sessions_dir


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Мини-чат с RAG и памятью задачи, день 25")
    parser.add_argument("--session", type=Path, default=None, help="файл сессии, чтобы продолжить диалог")
    parser.add_argument("--index", choices=INDEX_NAMES, default=DEFAULT_INDEX)
    parser.add_argument("--new", action="store_true", help="начать новую сессию, даже если файл уже есть")
    return parser.parse_args(argv)


def print_turn(payload: dict) -> None:
    if payload.get("restored_question") and payload["restored_question"] != payload.get("question"):
        print(f"Восстановленный вопрос: {payload['restored_question']}")
    print()
    print(payload.get("reply") or payload.get("answer") or "")
    print()


def print_history(session: ChatSession) -> None:
    if not session.history:
        return
    print(f"Продолжаю сессию {session.id} ({len(session.user_turns())} реплик пользователя).")
    for item in session.history:
        role = "Вы" if item.get("role") == "user" else "Ассистент"
        content = (item.get("content") or "").strip()
        print(f"{role}: {content}")
        print()


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    index_name = resolve_index_name(args.index)
    sessions_dir()
    path = args.session
    if path and path.exists() and not args.new:
        session = ChatSession.load(path)
        session.index_name = index_name
    else:
        session = ChatSession(path=path, index_name=index_name)
        session.save()
    agent = open_chat_agent(strategy=index_name, session=session)
    print("Мини-чат дня 25. История сохраняется, источники выводятся всегда.")
    print(f"Индекс: {index_name}. Сессия: {session.path}")
    print("Команды: /quit, /memory, /new, /help")
    print()
    print_history(session)
    while True:
        try:
            text = input("Вы: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nСессия сохранена.")
            session.save()
            return
        if not text:
            continue
        lowered = text.lower()
        if lowered in {"/quit", "/exit", "/q"}:
            session.save()
            print("Сессия сохранена.")
            return
        if lowered in {"/help", "/?"}:
            print("Задайте вопрос по корпусу. Неполные фразы вроде «а как это настроить?» будут восстановлены из истории.")
            print("Команды: /quit — выход, /memory — память задачи, /new — новая сессия.")
            continue
        if lowered == "/memory":
            print(session.memory.prompt_block())
            continue
        if lowered == "/new":
            session = ChatSession(index_name=index_name)
            session.save()
            agent = open_chat_agent(strategy=index_name, session=session)
            print(f"Новая сессия: {session.path}")
            continue
        try:
            payload = agent.handle(text)
        except (Exception, SystemExit) as error:
            print(f"Ошибка: {error}")
            continue
        print_turn(payload)


if __name__ == "__main__":
    main()
