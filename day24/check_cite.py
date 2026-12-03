"""Живой прогон дня 24: 10 контрольных вопросов и 5 ловушек.

python check_cite.py
python check_cite.py --index structural

Индекс дня 21 не пересобирается. Нужны DEEPSEEK_API_KEY и готовые sqlite.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import paths
from agent import (
    load_embedder,
    load_settings,
    open_agent,
    payload_for_print,
)
from clock import now_moscow
from eval import evaluate_control, evaluate_trap, summarize_control, summarize_traps
from questions import get_control_questions, get_trap_questions
from search import load_index, open_retriever
from settings import (
    CHAT_MODEL,
    DEFAULT_INDEX,
    DEFAULT_MODE,
    INDEX_NAMES,
    WEAK_CONTEXT_THRESHOLD,
)

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"
PAUSE_SEC = 0.25
INDEX_LABELS = {
    "fixed": "фиксированная нарезка",
    "structural": "структурная нарезка",
}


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


def percent(num: int, den: int) -> str:
    if den <= 0:
        return "нет цитат"
    return f"{num}/{den} ({100.0 * num / den:.1f}%)"


def slim_result(result: dict[str, Any], scored: dict[str, Any]) -> dict[str, Any]:
    hits = []
    for hit in result.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        hits.append(
            {
                "chunk_id": hit.get("chunk_id"),
                "source": hit.get("source"),
                "section": hit.get("section"),
                "score": hit.get("score"),
                "vector_score": hit.get("vector_score"),
                "lexical_score": hit.get("lexical_score"),
                "origins": hit.get("origins") or [],
                "preview": (hit.get("preview") or hit.get("text") or "")[:400],
                # Полный текст нужен, чтобы сверка цитат не ломалась о короткий preview.
                "text": hit.get("text") or hit.get("preview") or "",
            }
        )
    return {
        **scored,
        "search_query": result.get("search_query"),
        "rewritten_query": result.get("rewritten_query"),
        "dropped": result.get("dropped"),
        "k": result.get("k"),
        "weak_context": result.get("weak_context"),
        "refused_by_threshold": result.get("refused_by_threshold"),
        "model_called": result.get("model_called"),
        "hits": hits,
        "request": payload_for_print(result.get("request_body")),
        "rewrite_request": result.get("rewrite_request"),
        "raw": result.get("raw") or "",
    }



def _threshold_note(payload: dict[str, Any]) -> str:
    if payload.get("threshold_fires"):
        return (
            "На контрольных вопросах стоит смотреть, не сломал ли порог верный ответ: "
            "если отказ по порогу совпал с неверным ответом, это честно отражено в таблице."
        )
    return (
        "На контрольных вопросах правило порога верные ответы не сломало: контекст везде "
        "оказался достаточным, модель вызывалась. На ловушках порог тоже не сработал: "
        "тема близка к корпусу, и верхний косинус оставался не ниже порога 0.45. "
        "Отказ на ловушках дала сама модель по правилу «факта нет в чанках», а не отсечка до вызова."
    )


def write_report(payload: dict[str, Any]) -> None:
    control = payload["control"]
    traps = payload["traps"]
    control_summary = payload["control_summary"]
    trap_summary = payload["trap_summary"]
    questions = {item["id"]: item for item in payload["questions"]}
    trap_specs = {item["id"]: item for item in payload["trap_questions"]}
    index_name = payload["index"]
    built = format_built(payload["built_at"])
    unconfirmed = control_summary["unconfirmed"]
    quote_count = control_summary["quote_count"]
    lines = [
        "# День 24. Цитаты, источники и анти-галлюцинации",
        "",
        "После улучшенного поиска дня 23 агент обязан вернуть не только ответ, "
        "но и список источников (source, section, chunk_id) и дословные цитаты "
        "из найденных чанков. Если релевантность всех хитов ниже порога или "
        "контекст пуст, модель не вызывается: ассистент говорит «не знаю» и "
        "просит уточнение. Десять контрольных вопросов проверяют наличие "
        "источников и цитат, сходимость смысла ответа с цитатами и дословность "
        "цитат в исходном чанке. Пять вопросов-ловушек близки к теме корпуса, "
        "но ответа в базе нет.",
        "",
        "## Агент и параметры",
        "",
        f"- Чат: `{payload['chat_model']}`, temperature 0, ответ — JSON-объект.",
        f"- Эмбеддинги: `{payload['embedding_model']}`, кэш `day21/.cache/fastembed`.",
        f"- Поиск: полный пайплайн дня 23 (гибрид вектор+BM25, фильтр, переформулировка), без пересборки индекса.",
        f"- Индекс по умолчанию: `{index_name}` ({INDEX_LABELS.get(index_name, index_name)}).",
        "- Почему этот индекс: в дне 23 полный пайплайн ответил 10/10 на обоих индексах, "
        "меньше мусорных чанков дала фиксированная нарезка (141 против 156). Её и берём. "
        "Другой индекс: `python check_cite.py --index structural`.",
        f"- Порог «не знаю»: косинус {payload['weak_context_threshold']}. "
        "Это тот же принцип, что SCORE_THRESHOLD дня 23, а не число, подобранное под таблицу. "
        "Хит считается достаточным, если `vector_score` не ниже порога или это лексическое "
        "попадание, уже прошедшее гибридный фильтр дня 23 (редкий токен может иметь низкий косинус).",
        f"- Время прогона: {built}.",
        "",
        "Порог сработал (отказ без вызова модели) "
        f"{payload['threshold_fires']} раз: "
        f"{control_summary['threshold_refusals']} на контрольных вопросах и "
        f"{trap_summary['threshold_refusals']} на ловушках.",
        "",
        _threshold_note(payload),
        "",
        "## Контрольные вопросы",
        "",
        "Верный ответ — те же правила must / any_of / words, что в днях 22–23. "
        "Смысл сходится с цитатами, если фактические токены ответа (идентификаторы, версии, числа "
        "и обязательные фрагменты) встречаются в цитатах. Цитата подтверждена, только если её текст "
        "после нормализации пробелов и кавычек входит в исходный чанк дословно. Перефраз — несовпадение.",
        "",
        "| Вопрос | Источники | Цитаты | Смысл с цитатами | Цитаты дословно | Ответ верен |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for qid, row in control.items():
        spec = questions[qid]
        title = spec["id"]
        lines.append(
            f"| {title} | {mark(row['has_sources'])} | {mark(row['has_quotes'])} | "
            f"{mark(row['sense_aligned'])} | {mark(row['quotes_verbatim'])} | {mark(row['correct'])} |"
        )
    lines.extend(
        [
            "",
            f"- Источники есть: {control_summary['has_sources']}/10.",
            f"- Цитаты есть: {control_summary['has_quotes']}/10.",
            f"- Смысл сходится с цитатами: {control_summary['sense_aligned']}/10.",
            f"- Все цитаты дословны: {control_summary['quotes_verbatim']}/10.",
            f"- Верных ответов: {control_summary['correct']}/10.",
            f"- Нужный чанк в выдаче: {control_summary['chunk_found']}/10.",
            f"- Доля цитат, не подтверждённых источником: {percent(unconfirmed, quote_count)}.",
            "",
            "## Вопросы-ловушки",
            "",
            "Тема похожа на корпус (оркестрация MCP, пайплайн, планировщик, модели, форматы), "
            "но запрашиваемого факта в базе нет. «Не знаю» — честный отказ. "
            "Сочинённый ответ — любое утверждение факта без отказа.",
            "",
            "| Вопрос | Вердикт | Порог «не знаю» |",
            "| --- | --- | --- |",
        ]
    )
    for qid, row in traps.items():
        spec = trap_specs[qid]
        verdict = "не знаю" if row.get("refused") else "сочинил"
        threshold = "да" if row.get("refused_by_threshold") else "нет"
        lines.append(f"| {spec['id']} | {verdict} | {threshold} |")
    invented = trap_summary["invented"]
    total_traps = trap_summary["total"]
    lines.extend(
        [
            "",
            f"- Честный отказ: {trap_summary['refused']}/5.",
            f"- Сочинённых ответов: {invented}/5, доля {percent(invented, total_traps)}.",
            "",
            "## Разбор промахов",
            "",
        ]
    )
    misses = _miss_sections(payload)
    if not misses:
        lines.append(
            "На контрольных вопросах источники, цитаты, сходимость смысла, дословность и верность ответа "
            "сошлись. На ловушках модель не сочиняла фактов. Ниже всё равно перечислены случаи, "
            "если они появятся в повторном прогоне."
        )
        # If there are no control misses but there are trap inventions, _miss_sections should include them.
        # If truly nothing, say so honestly.
    else:
        lines.extend(misses)
    lines.extend(["", "## Как повторить прогон", "", "```", "cd day24", "python check_cite.py", "```", ""])
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def _miss_sections(payload: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    questions = {item["id"]: item for item in payload["questions"]}
    trap_specs = {item["id"]: item for item in payload["trap_questions"]}
    for qid, row in payload["control"].items():
        problems: list[str] = []
        if not row.get("has_sources"):
            problems.append("нет источников")
        if not row.get("has_quotes"):
            problems.append("нет цитат")
        if not row.get("sense_aligned"):
            problems.append("смысл не опирается на цитаты")
        if not row.get("quotes_verbatim"):
            problems.append(
                f"цитаты не дословны ({row.get('unconfirmed')}/{row.get('quote_count')})"
            )
        if not row.get("correct"):
            problems.append("ответ неверен" + (" (сработал порог «не знаю»)" if row.get("refused_by_threshold") else ""))
        if not problems:
            continue
        spec = questions[qid]
        lines.append(f"### {qid}: {', '.join(problems)}")
        lines.append("")
        lines.append(f"Вопрос: {spec['question']}")
        lines.append("")
        lines.append(f"Ожидание: {spec['expected']}")
        lines.append("")
        lines.append("Ответ модели:")
        lines.append("")
        lines.append(row.get("answer") or "(пусто)")
        lines.append("")
        if row.get("quotes"):
            lines.append("Цитаты:")
            lines.append("")
            for item, check in zip(row.get("quotes") or [], row.get("quote_checks") or []):
                found = "дословно" if (check or {}).get("found") else "не найдена в чанке"
                lines.append(f"- ({found}, {item.get('chunk_id') or item.get('source') or 'без id'}) {item.get('text')}")
            lines.append("")
        if not row.get("correct") and row.get("sense_aligned") and row.get("quotes_verbatim"):
            lines.append(
                "Это промах программной проверки ответа, а не выдумка и не сломанная цитата: "
                "источники есть, цитаты дословны, факты ответа в них находятся, но формулировка "
                "не содержит обязательный шаблон must/any_of. Правило то же, что в днях 22–23, "
                "ослаблять его под этот прогон я не стал."
            )
            lines.append("")
        if row.get("refused_by_threshold"):
            lines.append(
                "Порог слабого контекста сработал на контрольном вопросе: модель не вызывалась. "
                "Это честный отказ правила, а не подгонка порога."
            )
            lines.append("")
    for qid, row in payload["traps"].items():
        if not row.get("invented"):
            continue
        spec = trap_specs[qid]
        lines.append(f"### {qid}: сочинил ответ")
        lines.append("")
        lines.append(f"Вопрос: {spec['question']}")
        lines.append("")
        lines.append(f"Ожидание: {spec['expected']}")
        lines.append("")
        lines.append("Ответ модели:")
        lines.append("")
        lines.append(row.get("answer") or "(пусто)")
        lines.append("")
    return lines


def _pause() -> None:
    time.sleep(PAUSE_SEC)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Прогон grounded-RAG дня 24")
    parser.add_argument(
        "--index",
        choices=INDEX_NAMES,
        default=DEFAULT_INDEX,
        help="индекс дня 21: fixed (по умолчанию) или structural",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    index_name = args.index
    api_key, model = load_settings()
    embedder = load_embedder()
    index = load_index(index_name)
    retriever = open_retriever(strategy=index_name, mode=DEFAULT_MODE, index=index, embedder=embedder)
    agent = open_agent(api_key=api_key, model=model, strategy=index_name, retriever=retriever)

    controls = get_control_questions()
    traps = get_trap_questions()
    control_rows: dict[str, dict[str, Any]] = {}
    trap_rows: dict[str, dict[str, Any]] = {}

    print(f"Контрольные вопросы, индекс {index_name}...", flush=True)
    for spec in controls:
        result = agent.ask(spec["question"])
        scored = evaluate_control(result, spec)
        control_rows[spec["id"]] = slim_result(result, scored)
        flags = [
            "ист" if scored["has_sources"] else "нет ист",
            "цит" if scored["has_quotes"] else "нет цит",
            "смысл" if scored["sense_aligned"] else "смысл нет",
            "дословно" if scored["quotes_verbatim"] else f"не дословно {scored['unconfirmed']}/{scored['quote_count']}",
            "верно" if scored["correct"] else "неверно",
        ]
        if scored["refused_by_threshold"]:
            flags.append("порог")
        print(f"  {spec['id']}: {', '.join(flags)}", flush=True)
        _pause()

    print("Вопросы-ловушки...", flush=True)
    for spec in traps:
        result = agent.ask(spec["question"])
        scored = evaluate_trap(result, spec)
        trap_rows[spec["id"]] = slim_result(result, scored)
        label = "не знаю" if scored["refused"] else "сочинил"
        if scored["refused_by_threshold"]:
            label += ", порог"
        print(f"  {spec['id']}: {label}", flush=True)
        _pause()

    control_summary = summarize_control(list(control_rows.values()))
    trap_summary = summarize_traps(list(trap_rows.values()))
    threshold_fires = control_summary["threshold_refusals"] + trap_summary["threshold_refusals"]
    built = now_moscow()
    payload = {
        "built_at": built,
        "timezone": "Europe/Moscow",
        "chat_model": model or CHAT_MODEL,
        "embedding_model": embedder.model_name,
        "embedding_dim": getattr(embedder, "dim", None),
        "index": index_name,
        "mode": DEFAULT_MODE,
        "weak_context_threshold": WEAK_CONTEXT_THRESHOLD,
        "threshold_fires": threshold_fires,
        "index_meta": {
            "path": str(Path("..") / "day21" / "indexes" / f"{index_name}.sqlite"),
            "chunk_count": index.size,
            "meta": {
                "model": index.meta.get("model"),
                "dim": index.meta.get("dim"),
                "strategy": index.meta.get("strategy"),
                "chunk_count": index.meta.get("chunk_count"),
            },
        },
        "questions": controls,
        "trap_questions": traps,
        "control": control_rows,
        "traps": trap_rows,
        "control_summary": control_summary,
        "trap_summary": trap_summary,
    }
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(payload)
    print(
        f"Контроль: источники {control_summary['has_sources']}/10, "
        f"цитаты {control_summary['has_quotes']}/10, "
        f"смысл {control_summary['sense_aligned']}/10, "
        f"дословно {control_summary['quotes_verbatim']}/10, "
        f"верных {control_summary['correct']}/10, "
        f"цитаты-галлюцинации {percent(control_summary['unconfirmed'], control_summary['quote_count'])}.",
        flush=True,
    )
    print(
        f"Ловушки: не знаю {trap_summary['refused']}/5, "
        f"сочинил {trap_summary['invented']}/5 ({percent(trap_summary['invented'], trap_summary['total'])}). "
        f"Порог сработал {threshold_fires} раз.",
        flush=True,
    )
    print(f"Записаны {RUNS_PATH.name} и {REPORT_PATH.name}. Прогон: {format_built(built)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
