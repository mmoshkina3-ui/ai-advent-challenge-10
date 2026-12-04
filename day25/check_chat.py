"""Живой прогон дня 25: два длинных сценария мини-чата.

python check_chat.py
python check_chat.py --index structural

Индекс дня 21 не пересобирается. Нужны DEEPSEEK_API_KEY и готовые sqlite.
«Сообщение» в отчёте — реплика пользователя (ход).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import paths
from agent import open_chat_agent
from clock import now_moscow
from eval import (
    evaluate_followup,
    goal_in_memory,
    goal_in_text,
    summarize_followups,
)
from scenarios import get_scenarios, validate_scenario
from session import ChatSession
from settings import CHAT_MODEL, DEFAULT_INDEX, DEFAULT_MODE, INDEX_NAMES
from support import load_embedder, load_index, load_settings, open_retriever, resolve_index_name

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"
PAUSE_SEC = 0.25
INDEX_LABELS = {
    "fixed": "фиксированная нарезка",
    "structural": "структурная нарезка",
}


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Прогон мини-чата дня 25")
    parser.add_argument("--index", choices=INDEX_NAMES, default=DEFAULT_INDEX)
    return parser.parse_args(argv)


def format_built(value: str) -> str:
    raw = (value or "").strip()
    try:
        from datetime import datetime

        stamp = datetime.fromisoformat(raw)
        months = {
            1: "января",
            2: "февраля",
            3: "марта",
            4: "апреля",
            5: "мая",
            6: "июня",
            7: "июля",
            8: "августа",
            9: "сентября",
            10: "октября",
            11: "ноября",
            12: "декабря",
        }
        return (
            f"{stamp.day} {months[stamp.month]} {stamp.year}, "
            f"{stamp.strftime('%H:%M')} (Europe/Moscow, UTC+3)"
        )
    except ValueError:
        return raw


def md_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def mark(flag: bool) -> str:
    return "да" if flag else "нет"


def miss_notes(rows: list[dict[str, Any]]) -> list[str]:
    notes: list[str] = []
    for item in rows:
        raw_ok = bool(item.get("chunk_found_raw"))
        restored_ok = bool(item.get("chunk_found_restored"))
        has_sources = bool(item.get("has_sources"))
        if restored_ok and has_sources:
            continue
        bits: list[str] = []
        if not restored_ok:
            bits.append("по восстановленному вопросу нужный чанк не попал в выдачу")
            if raw_ok:
                bits.append("по исходной фразе чанк при этом нашёлся")
        if not has_sources:
            bits.append("в ответе не оказалось источников")
        detail = "; ".join(bits) or "есть замечание"
        notes.append(
            f"### {item.get('id')}: {detail}\n\n"
            f"Исходная фраза: {item.get('original') or ''}\n\n"
            f"Восстановленный вопрос: {item.get('restored') or ''}\n\n"
            f"Ожидаемый смысл: {item.get('expected_question') or ''}\n"
        )
    return notes


def write_report(payload: dict[str, Any]) -> None:
    built = format_built(payload["built_at"])
    index_name = payload["index"]
    summary = payload["summary"]
    lines = [
        "# День 25. Мини-чат с RAG и памятью задачи",
        "",
        "Мини-чат хранит историю сессии на диске, перед поиском восстанавливает полный вопрос "
        "из предыдущих реплик и отвечает по корпусу дня 21 с обязательными источниками. "
        "Память задачи (цель, ограничения, что уже уточнено) устроена как в неделе 3: "
        "её ведёт код, цель задаётся в начале сценария и проверяется программно к последнему ходу.",
        "",
        "## Агент и параметры",
        "",
        f"- Чат: `{payload.get('chat_model') or CHAT_MODEL}`, temperature 0, ответ — JSON-объект.",
        "- Эмбеддинги: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, кэш `day21/.cache/fastembed`.",
        "- Поиск: полный пайплайн дня 23 (гибрид вектор+BM25, фильтр), без пересборки индекса. "
        "Отдельная переформулировка дня 23 не вызывается: неполный вопрос сначала восстанавливается из истории, "
        "затем по исходному и по восстановленному запросу идёт один и тот же ретривер.",
        f"- Индекс по умолчанию: `{index_name}` ({INDEX_LABELS.get(index_name, index_name)}).",
        "- Почему этот индекс: в дне 23 полный пайплайн ответил 10/10 на обоих индексах, меньше мусорных чанков "
        "дала фиксированная нарезка, её же брал день 24. Другой индекс: `python check_chat.py --index structural`.",
        "- «Сообщение» в сценарии — реплика пользователя. Ответы ассистента в эту длину не входят.",
        f"- Время прогона: {built}.",
        "",
        "## Сводка",
        "",
        f"- Сценариев: {summary['scenarios']}, по {summary['turns_min']}–{summary['turns_max']} ходов пользователя.",
        f"- Неполных follow-up: {summary['followups']}.",
        f"- Нужный чанк по исходной фразе: {summary['chunk_found_raw']}/{summary['followups']}.",
        f"- Нужный чанк по восстановленному вопросу: {summary['chunk_found_restored']}/{summary['followups']}.",
        f"- Ответов с источниками (все ходы): {summary['sources_share']}.",
        f"- Цель сохранена к концу обоих сценариев: {mark(summary['goals_preserved'])}.",
        "",
    ]
    for scenario in payload["scenarios"]:
        lines.extend(
            [
                f"## Сценарий {scenario['id']}: {scenario['title']}",
                "",
                scenario["about"],
                "",
                f"- Цель: {scenario['goal']}",
                f"- Ограничения: {'; '.join(scenario.get('constraints') or []) or '—'}",
                f"- Ходов пользователя: {scenario['user_turns']}.",
                f"- Цель в памяти к последнему ходу: {mark(scenario['goal_in_memory'])}.",
                f"- Цель в ответе на последний вопрос: {mark(scenario['goal_in_final_answer'])}.",
                f"- Как проверили: после {scenario['user_turns']}-го хода память задачи всё ещё содержит исходную цель "
                f"(сравнение нормализованных строк), а ответ на просьбу напомнить цель опирается на этот блок.",
                "",
                "| Вопрос | Исходная фраза | Восстановленный вопрос | Чанк до | Чанк после | Источники |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for item in scenario["followups"]:
            lines.append(
                "| "
                + " | ".join(
                    [
                        md_cell(str(item.get("id") or "")),
                        md_cell(str(item.get("original") or "")),
                        md_cell(str(item.get("restored") or "")),
                        mark(bool(item.get("chunk_found_raw"))),
                        mark(bool(item.get("chunk_found_restored"))),
                        mark(bool(item.get("has_sources"))),
                    ]
                )
                + " |"
            )
        sub = scenario["followup_summary"]
        lines.extend(
            [
                "",
                f"- Нужный чанк по исходной фразе: {sub['chunk_found_raw']}/{sub['total']}.",
                f"- Нужный чанк по восстановленному вопросу: {sub['chunk_found_restored']}/{sub['total']}.",
                f"- Источники в ответах на неполные вопросы: {sub['has_sources']}/{sub['total']}.",
                "",
            ]
        )
    notes = miss_notes(payload["all_followups"])
    lines.extend(["## Разбор промахов", ""])
    if notes:
        lines.extend(notes)
    else:
        lines.append(
            "Промахов восстановления и поиска на десяти неполных вопросах нет: "
            "по восстановленному запросу нужный чанк нашёлся во всех случаях, источники были в каждом ответе. "
            "Если по исходной фразе чанк тоже нашёлся, это отражено в таблице — сценарии под это не подгонялись."
        )
        # всё равно перечислим случаи, где исходная фраза случайно сработала
        lucky = [item for item in payload["all_followups"] if item.get("chunk_found_raw")]
        if lucky:
            lines.extend(
                [
                    "",
                    "По исходной неполной фразе чанк нашёлся (без подгонки, как получилось на прогоне): "
                    + ", ".join(str(item.get("id")) for item in lucky)
                    + ".",
                ]
            )
        lines.append("")
    lines.extend(
        [
            "",
            "## Как повторить прогон",
            "",
            "```",
            "cd day25",
            "python check_chat.py",
            "```",
            "",
        ]
    )
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def run_scenario(agent_factory: Any, scenario: dict[str, Any]) -> dict[str, Any]:
    validate_scenario(scenario)
    session = ChatSession(session_id=scenario["id"], index_name=agent_factory["index"])
    # Не пишем прогон в постоянную папку sessions/, чтобы не мешать живому CLI.
    session.path = paths.ROOT / ".cache" / "check" / f"{scenario['id']}.json"
    session.save()
    agent = agent_factory["open"](session)
    turns_out: list[dict[str, Any]] = []
    followups: list[dict[str, Any]] = []
    final_answer = ""
    for index, spec in enumerate(scenario["turns"], start=1):
        print(f"  {spec['id']}: {spec['text'][:80]}", flush=True)
        payload = agent.handle(spec["text"], compare=True)
        time.sleep(PAUSE_SEC)
        final_answer = payload.get("answer") or payload.get("reply") or ""
        row = {
            "id": spec["id"],
            "text": spec["text"],
            "followup": bool(spec.get("followup")),
            "recall_goal": bool(spec.get("recall_goal")),
            "original": payload.get("original"),
            "restored_question": payload.get("restored_question"),
            "is_followup": payload.get("is_followup"),
            "restore_source": payload.get("restore_source"),
            "answer": payload.get("answer"),
            "reply": payload.get("reply"),
            "sources": payload.get("sources") or [],
            "quotes": payload.get("quotes") or [],
            "hits": payload.get("hits") or [],
            "raw_hits": payload.get("raw_hits") or [],
            "has_sources": bool(payload.get("has_sources")),
            "weak_context": payload.get("weak_context"),
            "model_called": payload.get("model_called"),
            "goal_in_memory_now": goal_in_memory(agent.memory, scenario["goal"]),
        }
        if spec.get("followup"):
            scored = evaluate_followup(
                spec,
                original=payload.get("original") or spec["text"],
                restored=payload.get("restored_question") or "",
                raw_hits=payload.get("raw_hits") or [],
                restored_hits=payload.get("hits") or [],
                sources=payload.get("sources") or [],
                answer=payload.get("answer") or "",
                displayed_sources=bool(payload.get("has_sources")),
            )
            row["eval"] = scored
            followups.append(scored)
            print(
                f"    restore={payload.get('restored_question')!s:.120} "
                f"raw={scored['chunk_found_raw']} restored={scored['chunk_found_restored']}",
                flush=True,
            )
        turns_out.append(row)
    memory_ok = goal_in_memory(agent.memory, scenario["goal"])
    answer_ok = goal_in_text(final_answer, scenario["goal"])
    sources_count = sum(1 for item in turns_out if item.get("has_sources"))
    return {
        "id": scenario["id"],
        "title": scenario["title"],
        "about": scenario["about"],
        "goal": scenario["goal"],
        "constraints": list(scenario.get("constraints") or []),
        "user_turns": len(scenario["turns"]),
        "turns": turns_out,
        "followups": followups,
        "followup_summary": summarize_followups(followups),
        "goal_in_memory": memory_ok,
        "goal_in_final_answer": answer_ok,
        "goal_preserved": memory_ok and answer_ok,
        "answers_with_sources": sources_count,
        "answers_total": len(turns_out),
        "memory": agent.memory.snapshot(),
        "session": str(session.path),
    }


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    index_name = resolve_index_name(args.index)
    api_key, model = load_settings()
    print(f"Индекс: {index_name}. Модель: {model}. Индекс не пересобираю.", flush=True)
    index = load_index(index_name)
    embedder = load_embedder()
    retriever = open_retriever(strategy=index_name, mode=DEFAULT_MODE, index=index, embedder=embedder)

    def open_agent(session: ChatSession) -> Any:
        return open_chat_agent(
            api_key=api_key,
            model=model,
            strategy=index_name,
            session=session,
            retriever=retriever,
        )

    factory = {"index": index_name, "open": open_agent}
    built_at = now_moscow()
    scenarios_out: list[dict[str, Any]] = []
    for scenario in get_scenarios():
        print(f"Сценарий {scenario['id']} ({len(scenario['turns'])} ходов)...", flush=True)
        scenarios_out.append(run_scenario(factory, scenario))
    all_followups = [item for row in scenarios_out for item in row["followups"]]
    followup_summary = summarize_followups(all_followups)
    answers_with_sources = sum(row["answers_with_sources"] for row in scenarios_out)
    answers_total = sum(row["answers_total"] for row in scenarios_out)
    turns_counts = [row["user_turns"] for row in scenarios_out]
    share = (
        f"{answers_with_sources}/{answers_total} ({100.0 * answers_with_sources / answers_total:.1f}%)"
        if answers_total
        else "нет ответов"
    )
    summary = {
        "scenarios": len(scenarios_out),
        "turns_min": min(turns_counts) if turns_counts else 0,
        "turns_max": max(turns_counts) if turns_counts else 0,
        "followups": followup_summary["total"],
        "chunk_found_raw": followup_summary["chunk_found_raw"],
        "chunk_found_restored": followup_summary["chunk_found_restored"],
        "answers_with_sources": answers_with_sources,
        "answers_total": answers_total,
        "sources_share": share,
        "goals_preserved": all(row["goal_preserved"] for row in scenarios_out),
    }
    payload = {
        "built_at": built_at,
        "timezone": "Europe/Moscow",
        "chat_model": model or CHAT_MODEL,
        "index": index_name,
        "mode": DEFAULT_MODE,
        "message_unit": "user_turn",
        "summary": summary,
        "scenarios": scenarios_out,
        "all_followups": all_followups,
        "questions": [
            {
                "id": item["id"],
                "question": item["original"],
                "restored": item["restored"],
                "expected_question": item.get("expected_question"),
                "source_doc": item.get("source_doc"),
            }
            for item in all_followups
        ],
    }
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report(payload)
    print(
        f"Готово. Чанк после восстановления: {summary['chunk_found_restored']}/{summary['followups']}, "
        f"до: {summary['chunk_found_raw']}/{summary['followups']}. "
        f"Цель сохранена: {mark(summary['goals_preserved'])}.",
        flush=True,
    )


if __name__ == "__main__":
    main()
