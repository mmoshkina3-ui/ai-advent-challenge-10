"""Живой прогон дня 22: 10 вопросов с RAG и без RAG, проверка поиска, runs.json и report.md.

python check_rag.py
Индекс дня 21 не пересобирается. Нужны DEEPSEEK_API_KEY и готовый structural.sqlite.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from agent import (
    DEFAULT_CHAT_MODEL,
    ROOT,
    load_embedder,
    load_index,
    load_settings,
    open_agent,
    payload_for_print,
)
from eval import (
    answer_is_correct,
    classify_error,
    error_label,
    needed_chunk_found,
    summarize_rows,
)
from questions import DEFAULT_K, DEFAULT_STRATEGY, get_questions
from store import now_moscow

RUNS_PATH = ROOT / "runs.json"
REPORT_PATH = ROOT / "report.md"
PAUSE_SEC = 0.25


def slim_hits(hits: list[dict], preview: int = 280) -> list[dict]:
    rows = []
    for hit in hits:
        rows.append(
            {
                "chunk_id": hit.get("chunk_id"),
                "source": hit.get("source"),
                "title": hit.get("title"),
                "section": hit.get("section"),
                "score": hit.get("score"),
                "preview": (hit.get("text") or hit.get("preview") or "")[:preview],
            }
        )
    return rows


def evaluate_question(spec: dict, bare: dict, rag: dict) -> dict:
    bare_answer = bare.get("answer") or ""
    rag_answer = rag.get("answer") or ""
    hits = rag.get("hits") or []
    bare_ok = answer_is_correct(bare_answer, spec)
    rag_ok = answer_is_correct(rag_answer, spec)
    found = needed_chunk_found(hits, spec)
    error = classify_error(rag_correct=rag_ok, chunk_found=found)
    return {
        "id": spec["id"],
        "question": spec["question"],
        "expected": spec["expected"],
        "source_doc": spec["source_doc"],
        "expected_section": spec.get("expected_section") or "",
        "bare_answer": bare_answer,
        "rag_answer": rag_answer,
        "bare_correct": bare_ok,
        "rag_correct": rag_ok,
        "chunk_found": found,
        "error": error,
        "error_label": error_label(error),
        "k": rag.get("k") or 0,
        "strategy": rag.get("strategy") or DEFAULT_STRATEGY,
        "hits": slim_hits(hits),
        "bare_request": payload_for_print(bare.get("request_body")),
        "rag_request": payload_for_print(rag.get("request_body")),
    }



def format_built(value: str) -> str:
    raw = (value or "").strip()
    try:
        from datetime import datetime
        stamp = datetime.fromisoformat(raw)
        months = {
            1: "января", 2: "февраля", 3: "марта", 4: "апреля",
            5: "мая", 6: "июня", 7: "июля", 8: "августа",
            9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
        }
        return f"{stamp.day} {months[stamp.month]} {stamp.year}, {stamp.strftime('%H:%M')}"
    except ValueError:
        return raw


def mark(flag: bool) -> str:
    return "да" if flag else "нет"


def md_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def write_report(payload: dict) -> None:
    summary = payload["summary"]
    rows = payload["questions"]
    built = payload["built_at"]
    model = payload["chat_model"]
    embed = payload["embedding_model"]
    k = payload["k"]
    strategy = payload["strategy"]
    lines = [
        "# День 22. Первый RAG-запрос",
        "",
        "Агент отвечает в двух режимах одной и той же моделью: без RAG вопрос уходит как есть, "
        "с RAG сначала ищутся чанки в индексе дня 21, затем вопрос и фрагменты с метаданными "
        "собираются в запрос. В RAG-промпте модель должна опираться только на переданные чанки "
        "и не выдумывать факты, которых в контексте нет.",
        "",
        "## Агент и индекс",
        "",
        f"- Чат: `{model}`, temperature 0.",
        f"- Индекс по умолчанию: `{strategy}` (`day21/indexes/{strategy}.sqlite`), открывается без повторной генерации векторов. Другую стратегию можно передать в код (`load_index(\"fixed\")`).",
        f"- Поиск: косинус, топ-k = {k}.",
        f"- Эмбеддинги: `{embed}`, кэш `day21/.cache/fastembed`.",
        "- Запуск из папки `day22`: модули дня 21 импортируются через соседний каталог.",
        "",
        "## Контрольные вопросы и правила оценки",
        "",
        "Десять вопросов составлены по учебному корпусу дня 21 (отчёты, PDF и код этого репозитория). "
        "Для каждого зафиксированы ожидание и документ-источник. Вопросы про факты именно этого учебного прогона "
        "(коды, числа, имена инструментов, детали пайплайна и планировщика), а не общие знания.",
        "",
        "Верный ответ: в тексте есть все обязательные фрагменты (`must`), из каждой группы вариантов — хотя бы один, "
        "а указанные `words` встречаются как отдельные токены. При сравнении запятая в числах равна точке (`97,5` = `97.5`), пробелы между цифрами убираются (`17 149` = `17149`), знаки `:;,—–-` становятся пробелом, звёздочки и обратные кавычки markdown снимаются. "
        "Регистр важен там, где это часть идентификатора: код `ORCH-20-BRIEF` и id `mcp` не считаются найденными в `MCP`.",
        "",
        "Нужный чанк в выдаче: все подстроки `evidence` встречаются в текстах чанков из `source_doc` (можно в разных чанках топ-k).",
        "",
        "Промах поиска: RAG-ответ неверен и нужного чанка в выдаче нет. "
        "Промах генерации: чанк нашли, но ответ не совпал с ожиданием. "
        "Если ответ верен, тип ошибки не ставится; отсутствие чанка при верном ответе учитывается только в метрике поиска.",
        "",
        f"Цифры — из живого прогона `python check_rag.py` {format_built(built)} (Europe/Moscow, UTC+3).",
        "",
        "## Сводка",
        "",
        f"- Без RAG верно: **{summary['bare_correct']}/10**.",
        f"- С RAG верно: **{summary['rag_correct']}/10**.",
        f"- Нужный чанк не нашёлся: **{summary['chunk_miss']}/10**.",
        f"- Промахов поиска: **{summary['retrieval_errors']}**.",
        f"- Промахов генерации: **{summary['generation_errors']}**.",
        "",
        "## Таблица прогона",
        "",
        "| id | Вопрос | Ожидание | Документ | Без RAG | С RAG | Чанк найден | Ошибка |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            "| {id} | {question} | {expected} | `{source}` | {bare} | {rag} | {chunk} | {error} |".format(
                id=row["id"],
                question=md_cell(row["question"]),
                expected=md_cell(row["expected"]),
                source=row["source_doc"],
                bare=mark(row["bare_correct"]),
                rag=mark(row["rag_correct"]),
                chunk=mark(row["chunk_found"]),
                error=row.get("error_label") or "—",
            )
        )
    lines.extend(["", "## Разбор ошибок", ""])
    mistakes = [row for row in rows if row.get("error")]
    if not mistakes:
        lines.append("На всех десяти вопросах RAG-ответ совпал с ожиданием. Промахов поиска и генерации нет.")
    else:
        for row in mistakes:
            kind = row.get("error_label") or row.get("error")
            lines.append(f"### {row['id']}: {kind}")
            lines.append("")
            lines.append(f"Вопрос: {row['question']}")
            lines.append("")
            lines.append(f"Ожидание: {row['expected']}")
            lines.append("")
            if row.get("error") == "retrieval":
                sources = ", ".join(
                    f"`{item.get('source')}` ({item.get('section') or 'без секции'})"
                    for item in (row.get("hits") or [])
                ) or "выдача пуста"
                lines.append(f"В топ-{k} не нашлись все признаки нужного фрагмента из `{row['source_doc']}` (все подстроки evidence). В выдаче: {sources}.")
            else:
                top = (row.get("hits") or [{}])[0]
                lines.append(
                    "Нужный чанк был в выдаче"
                    + (f" (верхний из источника: `{top.get('source')}`, секция «{top.get('section') or ''}»)." if top.get("source") else ".")
                )
            lines.append("")
            lines.append("Ответ с RAG:")
            lines.append("")
            lines.append((row.get("rag_answer") or "").strip() or "(пусто)")
            lines.append("")
    lines.extend(
        [
            "## Как запустить",
            "",
            "Из папки `day22`:",
            "",
            "```",
            "pip install -r ../day21/requirements.txt",
            "python -m unittest test_rag.py",
            "python check_rag.py",
            "```",
            "",
            "Тесты сеть, ключ и модель эмбеддингов не требуют: чат и поиск заменены заглушками. "
            "Живой прогон читает готовый индекс дня 21, вызывает DeepSeek дважды на каждый вопрос "
            "(без RAG и с RAG) и пишет `runs.json` и этот отчёт. Ключ — `DEEPSEEK_API_KEY` в окружении "
            "или в `day22/.env` / `day02/.env`. Если sqlite индекса нет, прогон не пересобирает его, "
            "а просит сначала выполнить `python check_index.py` в `day21`.",
            "",
            "## Ограничения",
            "",
            f"k зафиксирован и равен {k}: больше чанков могло бы подстраховать поиск, но в контекст ушло бы больше шума.",
            "",
            "Модель эмбеддингов небольшая (MiniLM, 384 измерения). Формулировка вопроса влияет на выдачу, "
            "поэтому критерии «нужный чанк» и «верный ответ» зафиксированы заранее и не подгонялись после прогона.",
            "",
            "Без RAG модель иногда угадывает общий факт (например, типичный формат API), но не знает коды и числа именно этого репозитория.",
            "",
            "Тела запросов к модели (без ключа и заголовков) лежат в `runs.json`.",
            "",
        ]
    )
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    api_key, model = load_settings()
    print(f"Модель чата: {model}. Индекс: {DEFAULT_STRATEGY}, k={DEFAULT_K}.", flush=True)
    print("Открываю индекс дня 21 без пересборки...", flush=True)
    index = load_index(DEFAULT_STRATEGY)
    embedder = load_embedder()
    print(
        f"Индекс: {index.size} чанков, модель эмбеддингов {embedder.model_name}, "
        f"файл {index.path}.",
        flush=True,
    )
    agent = open_agent(api_key=api_key, model=model, strategy=DEFAULT_STRATEGY, k=DEFAULT_K, index=index, embedder=embedder)
    questions = get_questions()
    rows: list[dict] = []
    for spec in questions:
        print(f"\n{spec['id']}: без RAG...", flush=True)
        bare = agent.ask(spec["question"], use_rag=False)
        time.sleep(PAUSE_SEC)
        print(f"{spec['id']}: с RAG...", flush=True)
        rag = agent.ask(spec["question"], use_rag=True)
        row = evaluate_question(spec, bare, rag)
        rows.append(row)
        print(
            f"  без RAG {'верно' if row['bare_correct'] else 'нет'}, "
            f"с RAG {'верно' if row['rag_correct'] else 'нет'}, "
            f"чанк {'найден' if row['chunk_found'] else 'не найден'}"
            + (f", {row['error_label']}" if row["error_label"] else ""),
            flush=True,
        )
        time.sleep(PAUSE_SEC)
    summary = summarize_rows(rows)
    built = now_moscow()
    payload = {
        "built_at": built,
        "timezone": "Europe/Moscow",
        "chat_model": model or DEFAULT_CHAT_MODEL,
        "embedding_model": embedder.model_name,
        "embedding_dim": getattr(embedder, "dim", None) or index.meta.get("dim"),
        "strategy": DEFAULT_STRATEGY,
        "k": DEFAULT_K,
        "index": {
            "path": str(Path("..") / "day21" / "indexes" / f"{DEFAULT_STRATEGY}.sqlite"),
            "chunk_count": index.size,
            "meta": {
                "model": index.meta.get("model"),
                "dim": index.meta.get("dim"),
                "strategy": index.meta.get("strategy"),
                "chunk_count": index.meta.get("chunk_count"),
            },
        },
        "summary": summary,
        "questions": rows,
    }
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(payload)
    print(
        f"\nИтого: без RAG {summary['bare_correct']}/10, с RAG {summary['rag_correct']}/10, "
        f"чанк не нашёлся {summary['chunk_miss']}/10, "
        f"промах поиска {summary['retrieval_errors']}, промах генерации {summary['generation_errors']}.",
        flush=True,
    )
    print(f"Записаны {RUNS_PATH.name} и {REPORT_PATH.name}.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
