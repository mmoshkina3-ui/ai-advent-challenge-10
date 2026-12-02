"""Живой прогон дня 23: 10 вопросов, 4 стратегии поиска, оба индекса.

python check_rag.py
Индекс дня 21 не пересобирается. Нужны DEEPSEEK_API_KEY и готовые sqlite.
Генерация ответов — для базового вектора и полного пайплайна (hybrid + фильтр + rewrite).
Переформулировка вызывается один раз на вопрос, не на каждый индекс.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import paths
from store import now_moscow

from agent import (
    DEFAULT_CHAT_MODEL,
    build_rag_messages,
    load_embedder,
    load_index,
    load_settings,
    payload_for_print,
    ChatClient,
)
from eval import evaluate_answer, evaluate_retrieval
from hits import slim_hits
from questions import get_questions
from retrieve import RetrieveConfig, Retriever
from rewrite import build_rewrite_messages, parse_rewrite
from settings import (
    CHAT_MODEL,
    GENERATION_MODES,
    INDEX_NAMES,
    LEXICAL_K,
    IDENTIFIER_LOOKAHEAD,
    LEXICAL_KEEP_RANK,
    LEXICAL_KEEP_RATIO,
    LEXICAL_QUOTA,
    RRF_K,
    SCORE_THRESHOLD,
    SEARCH_MODES,
    TOP_K_AFTER,
    TOP_K_BEFORE,
    TOP_K_FULL_CAP,
)

RUNS_PATH = paths.ROOT / "runs.json"
REPORT_PATH = paths.ROOT / "report.md"
PAUSE_SEC = 0.25
MODE_LABELS = {
    "vector": "только вектор",
    "vector_filter": "вектор + фильтр/реранк",
    "hybrid": "вектор + лексический поиск",
    "rewrite": "с переформулировкой",
    "full": "hybrid + фильтр + rewrite",
}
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
        return f"{stamp.day} {months[stamp.month]} {stamp.year}, {stamp.strftime('%H:%M')}"
    except ValueError:
        return raw


def md_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def mark(flag: bool) -> str:
    return "да" if flag else "нет"


def condition_key(index_name: str, mode: str) -> str:
    return f"{index_name}:{mode}"


def summarize_retrieval(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    found = sum(1 for row in rows if row.get("chunk_found"))
    junk = sum(int(row.get("junk") or 0) for row in rows)
    return {
        "total": total,
        "chunk_found": found,
        "chunk_miss": total - found,
        "junk_sum": junk,
        "junk_mean": round(junk / total, 2) if total else 0.0,
        "context_mean": round(sum(int(row.get("context_size") or 0) for row in rows) / total, 2) if total else 0.0,
    }


def summarize_generation(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    correct = sum(1 for row in rows if row.get("correct"))
    found = sum(1 for row in rows if row.get("chunk_found"))
    retrieval = sum(1 for row in rows if row.get("error") == "retrieval")
    generation = sum(1 for row in rows if row.get("error") == "generation")
    junk = sum(int(row.get("junk") or 0) for row in rows)
    return {
        "total": total,
        "correct": correct,
        "chunk_found": found,
        "chunk_miss": total - found,
        "retrieval_errors": retrieval,
        "generation_errors": generation,
        "junk_sum": junk,
        "junk_mean": round(junk / total, 2) if total else 0.0,
    }


def choose_winner(retrieval: dict[str, dict[str, Any]]) -> dict[str, Any]:
    scores = {"fixed": 0, "structural": 0}
    junk = {"fixed": 0, "structural": 0}
    for mode in SEARCH_MODES:
        for index_name in INDEX_NAMES:
            item = retrieval[condition_key(index_name, mode)]
            scores[index_name] += item["chunk_found"]
            junk[index_name] += item["junk_sum"]
    if scores["structural"] > scores["fixed"]:
        winner = "structural"
        reason = "больше попаданий нужного чанка суммарно по четырём стратегиям поиска"
    elif scores["fixed"] > scores["structural"]:
        winner = "fixed"
        reason = "больше попаданий нужного чанка суммарно по четырём стратегиям поиска"
    elif junk["structural"] < junk["fixed"]:
        winner = "structural"
        reason = "число попаданий одинаково, меньше мусорных чанков в контексте"
    elif junk["fixed"] < junk["structural"]:
        winner = "fixed"
        reason = "число попаданий одинаково, меньше мусорных чанков в контексте"
    else:
        winner = "tie"
        reason = "и попадания, и количество мусора совпали"
    return {"winner": winner, "reason": reason, "chunk_found": scores, "junk_sum": junk}


def write_report(payload: dict[str, Any]) -> None:
    built = format_built(payload["built_at"])
    params = payload["parameters"]
    retrieval = payload["retrieval_summary"]
    generation = payload["generation_summary"]
    winner = payload["chunking_winner"]
    questions = payload["questions"]
    winner_name = INDEX_LABELS.get(winner["winner"], "ничья")
    lines = [
        "# День 23. Реранкинг и фильтрация",
        "",
        "После поиска дня 22 добавлен второй этап: порог косинуса и эвристический реранк, "
        "лексический поиск BM25, слияние с векторной выдачей через RRF и переформулировка "
        "вопроса моделью перед поиском. Десять контрольных вопросов прогнаны на четырёх "
        "стратегиях поиска и обоих индексах дня 21. Генерация ответов — для базового вектора "
        "и полного пайплайна (hybrid + фильтр/реранк + rewrite).",
        "",
        "## Агент и параметры",
        "",
        f"- Чат: `{payload['chat_model']}`, temperature 0.",
        f"- Эмбеддинги: `{payload['embedding_model']}`, кэш `day21/.cache/fastembed`.",
        f"- Индексы: `day21/indexes/fixed.sqlite` и `day21/indexes/structural.sqlite`, без пересборки.",
        f"- Топ-K до фильтра: {params['k_before']}. Топ-K после фильтра в сравнительных режимах: {params['k_after']}.",
        f"- Порог отсечения (косинус): {params['score_threshold']}. Если после фильтра чанков нет, в контекст уходит пустой список, без подстановки мусора.",
        f"- BM25: k1={params['bm25_k1']}, b={params['bm25_b']}, лексических кандидатов {params['lexical_k']}. Токенизатор сохраняет идентификаторы целиком (`__empty__`, `notes-pipeline`, версии).",
        f"- Слияние: Reciprocal Rank Fusion, k={params['rrf_k']}.",
        f"- В полном пайплайне лексический хит сохраняется при балле не ниже {params['lexical_keep_ratio']} от лучшего BM25, если он в топ-{params['lexical_keep_rank']} лексики, или при точном совпадении идентификатора, даже если косинус ниже порога.",
        f"- Эвристический реранк полного пайплайна опирается на RRF, а не на чистый косинус: надбавка {params['overlap_weight']} за долю общих токенов и {params['identifier_weight']} за совпадение идентификатора.",
        f"- Полный пайплайн ищет по объединению исходного вопроса и переформулировки, в контекст добирает до {params['full_cap']} чанков: квота {params['lexical_quota']} лучших лексических и до {params['identifier_lookahead']} соседей за топ-K с новым идентификатором. Уже найденные чанки не вытесняются.",
        "- Режимы поиска: только вектор; вектор + фильтр/реранк; вектор + лексический поиск (RRF); вектор по переформулированному запросу. Эти режимы не подгоняются под полный пайплайн.",
        "- Полный пайплайн для генерации: переформулировка + гибридный поиск по обоим запросам + гибридный фильтр + реранк по RRF + добор лексики и идентификаторов.",
        "- Переформулировка — один вызов модели на вопрос, один и тот же текст для обоих индексов. Точные идентификаторы из исходного вопроса сохраняются и при необходимости дописываются к переписанному запросу.",
        "",
        "## Контрольные вопросы и правила оценки",
        "",
        "Десять вопросов по учебному корпусу дня 21. В набор входят формулировки, где вектор "
        "может промахнуться: точное имя функции (`is_search_empty`), текст ошибки "
        "(«планировщик уже запущен»), номер версии (`gemma-4-31b-it:free`), редкий маркер "
        "(`__empty__`) и известный промах дня 22 (`notes-pipeline` и id заметок). "
        "Если вектор всё же нашёл нужный чанк, это прямо отмечено, без подгонки.",
        "",
        "Верный ответ: все фрагменты `must`, хотя бы один вариант из каждой группы `any_of`, "
        "и `words` как отдельные токены. Сравнение такое же, как в дне 22: запятая в числах "
        "равна точке, пробелы между цифрами убираются, знаки `:;,—–-` становятся пробелом, "
        "markdown-разметка снимается. Регистр важен для идентификаторов вроде `mcp`.",
        "",
        "Нужный чанк в выдаче: все подстроки `evidence` встречаются в текстах чанков из "
        "`source_doc` (можно в разных чанках контекста). Мусор — чанк контекста не из "
        "`source_doc` или без подстрок evidence. Ниже сумма и среднее числа мусорных чанков "
        "по десяти вопросам.",
        "",
        f"Цифры — из живого прогона `python check_rag.py` {built} (Europe/Moscow, UTC+3).",
        "",
        "## Сводка поиска",
        "",
        "| Индекс | Стратегия | Чанк найден | Мусор, сумма | Мусор, среднее | Средний размер контекста |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for index_name in INDEX_NAMES:
        for mode in SEARCH_MODES:
            item = retrieval[condition_key(index_name, mode)]
            lines.append(
                f"| {INDEX_LABELS[index_name]} | {MODE_LABELS[mode]} | "
                f"{item['chunk_found']}/{item['total']} | {item['junk_sum']} | "
                f"{item['junk_mean']} | {item['context_mean']} |"
            )
    lines.extend(
        [
            "",
            "### Какая стратегия нарезки выиграла",
            "",
        ]
    )
    if winner["winner"] == "tie":
        lines.append(
            f"Ничья: у обеих нарезок по {winner['chunk_found']['structural']} попаданий "
            f"суммарно за четыре стратегии (максимум {4 * 10}). Мусор тоже совпал "
            f"({winner['junk_sum']['structural']}). {winner['reason'].capitalize()}."
        )
    else:
        other = "fixed" if winner["winner"] == "structural" else "structural"
        other_label = {
            "fixed": "фиксированной нарезки",
            "structural": "структурной нарезки",
        }[other]
        found_wins = winner["chunk_found"][winner["winner"]]
        found_other = winner["chunk_found"][other]
        lines.append(
            f"Выиграла **{winner_name}**: {found_wins} попаданий "
            f"нужного чанка суммарно по четырём стратегиям против "
            f"{found_other} у {other_label}. "
            f"Мусорных чанков: {winner['junk_sum'][winner['winner']]} против "
            f"{winner['junk_sum'][other]}. {winner['reason'].capitalize()}."
        )
    lines.extend(["", "## Таблица поиска по вопросам", ""])
    header = "| id | Вопрос | Документ"
    sep = "| --- | --- | ---"
    for index_name in INDEX_NAMES:
        for mode in SEARCH_MODES:
            header += f" | {INDEX_LABELS[index_name]}, {MODE_LABELS[mode]}"
            sep += " | ---"
    header += " |"
    sep += " |"
    lines.extend([header, sep])
    for spec in questions:
        qid = spec["id"]
        row = f"| {qid} | {md_cell(spec['question'])} | `{spec['source_doc']}`"
        for index_name in INDEX_NAMES:
            for mode in SEARCH_MODES:
                cell = payload["retrieval"][condition_key(index_name, mode)][qid]
                found = mark(cell["chunk_found"])
                junk = cell["junk"]
                row += f" | {found}, мусор {junk}"
        lines.append(row + " |")
    lines.extend(
        [
            "",
            "## Переформулировка запросов",
            "",
            "Один вызов модели на вопрос. Выдача «с переформулировкой» — это векторный поиск "
            "по переписанному запросу; её можно сравнить со столбцом «только вектор».",
            "",
            "| id | Исходный вопрос | Переформулированный запрос |",
            "| --- | --- | --- |",
        ]
    )
    for spec in questions:
        rewritten = payload["rewrites"].get(spec["id"], {})
        lines.append(
            f"| {spec['id']} | {md_cell(spec['question'])} | {md_cell(rewritten.get('rewritten') or '—')} |"
        )
    lines.extend(
        [
            "",
            "## Генерация ответов",
            "",
            "Модель `deepseek-flash` отвечает по чанкам базового вектора и полного пайплайна.",
            "",
            "| Индекс | Пайплайн | Верных ответов | Чанк найден | Промах поиска | Промах генерации | Мусор, сумма |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for index_name in INDEX_NAMES:
        for mode in GENERATION_MODES:
            item = generation[condition_key(index_name, mode)]
            lines.append(
                f"| {INDEX_LABELS[index_name]} | {MODE_LABELS[mode]} | "
                f"{item['correct']}/{item['total']} | {item['chunk_found']}/{item['total']} | "
                f"{item['retrieval_errors']} | {item['generation_errors']} | {item['junk_sum']} |"
            )
    lines.extend(
        [
            "",
            "| id | Индекс | Пайплайн | Верно | Чанк | Мусор | Ошибка |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for spec in questions:
        for index_name in INDEX_NAMES:
            for mode in GENERATION_MODES:
                cell = payload["generation"][condition_key(index_name, mode)][spec["id"]]
                lines.append(
                    f"| {spec['id']} | {INDEX_LABELS[index_name]} | {MODE_LABELS[mode]} | "
                    f"{mark(cell['correct'])} | {mark(cell['chunk_found'])} | {cell['junk']} | "
                    f"{md_cell(cell.get('error_label') or '—')} |"
                )
    lines.extend(["", "## Разбор промахов", ""])
    lines.extend(_miss_sections(payload))
    lines.extend(
        [
            "",
            "## Как запустить",
            "",
            "Из папки `day23`:",
            "",
            "```",
            "pip install -r ../day21/requirements.txt",
            "python -m unittest test_rerank.py",
            "python check_rag.py",
            "```",
            "",
            "Тесты сеть, ключ и модель эмбеддингов не требуют: чат и поиск заменены заглушками. "
            "Живой прогон читает готовые индексы дня 21, один раз переформулирует каждый вопрос, "
            "оценивает поиск на восьми условиях (4 стратегии × 2 индекса) и генерирует ответы "
            "для вектора и полного пайплайна на обоих индексах. Ключ — `DEEPSEEK_API_KEY` "
            "в окружении или в `day23/.env` / `day22/.env` / `day02/.env`. Если sqlite индекса нет, "
            "прогон его не пересобирает, а просит сначала выполнить `python check_index.py` в `day21`.",
            "",
            "## Ограничения",
            "",
            "Тяжёлый cross-encoder не используется: фильтр — порог косинуса, реранк — лексическая "
            "эвристика. Так проще повторить прогон на Windows без новой модели.",
            "",
            "Модель эмбеддингов небольшая (MiniLM, 384 измерения). Порог и K зафиксированы заранее "
            "и не подгонялись после просмотра таблицы. Переформулировка зависит от модели: если "
            "она вернула пустую или слишком длинную строку, берётся исходный вопрос.",
            "",
            "Тела запросов к модели (без ключа и заголовков) лежат в `runs.json`.",
            "",
        ]
    )
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def _miss_sections(payload: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    questions = {item["id"]: item for item in payload["questions"]}
    # Retrieval misses for vector vs others
    helped: list[str] = []
    still: list[str] = []
    for qid, spec in questions.items():
        for index_name in INDEX_NAMES:
            vector = payload["retrieval"][condition_key(index_name, "vector")][qid]
            others = {
                mode: payload["retrieval"][condition_key(index_name, mode)][qid]
                for mode in SEARCH_MODES
                if mode != "vector"
            }
            if not vector["chunk_found"]:
                rescued = [mode for mode, row in others.items() if row["chunk_found"]]
                if rescued:
                    helped.append(
                        f"- `{qid}` / {INDEX_LABELS[index_name]}: вектор не нашёл чанк, помогли "
                        + ", ".join(MODE_LABELS[mode] for mode in rescued)
                        + "."
                    )
                else:
                    still.append(
                        f"- `{qid}` / {INDEX_LABELS[index_name]}: вектор не нашёл чанк, остальные стратегии тоже не нашли."
                    )
            else:
                lost = [mode for mode, row in others.items() if not row["chunk_found"]]
                if lost:
                    still.append(
                        f"- `{qid}` / {INDEX_LABELS[index_name]}: вектор нашёл чанк, но он пропал после "
                        + ", ".join(MODE_LABELS[mode] for mode in lost)
                        + "."
                    )
    if helped:
        lines.append("### Где лексика, фильтр или переформулировка помогли поиску")
        lines.append("")
        lines.extend(helped)
        lines.append("")
    if still:
        lines.append("### Где поиск всё ещё промахнулся или фильтр отсёк нужный чанк")
        lines.append("")
        lines.extend(still)
        lines.append("")
    gen_misses: list[str] = []
    for qid, spec in questions.items():
        for index_name in INDEX_NAMES:
            for mode in GENERATION_MODES:
                cell = payload["generation"][condition_key(index_name, mode)][qid]
                if not cell.get("error"):
                    continue
                hits = cell.get("hits") or []
                sources = "; ".join(
                    f"{item.get('source') or '—'} / {item.get('section') or 'без секции'}"
                    for item in hits
                ) or "выдача пуста"
                gen_misses.append(
                    f"### {qid}, {INDEX_LABELS[index_name]}, {MODE_LABELS[mode]}: {cell.get('error_label')}"
                )
                gen_misses.append("")
                gen_misses.append(f"Вопрос: {spec['question']}")
                gen_misses.append("")
                gen_misses.append(f"Ожидание: {spec['expected']}")
                gen_misses.append("")
                gen_misses.append(f"Выдача: {sources}.")
                gen_misses.append("")
                gen_misses.append("Ответ модели:")
                gen_misses.append("")
                gen_misses.append(cell.get("answer") or "(пустой ответ)")
                gen_misses.append("")
    if not helped and not still and not gen_misses:
        lines.append("Промахов поиска и генерации в этом прогоне нет.")
        return lines
    lines.extend(gen_misses)
    return lines


def _pause() -> None:
    time.sleep(PAUSE_SEC)


def main() -> int:
    api_key, model = load_settings()
    embedder = load_embedder()
    chat = ChatClient(api_key, model)
    questions = get_questions()
    retrievers: dict[str, Retriever] = {}
    index_meta: dict[str, Any] = {}
    for name in INDEX_NAMES:
        index = load_index(name)
        retrievers[name] = Retriever(
            index,
            embedder,
            config=RetrieveConfig(index_name=name),
        )
        index_meta[name] = {
            "path": str(Path("..") / "day21" / "indexes" / f"{name}.sqlite"),
            "chunk_count": index.size,
            "meta": {
                "model": index.meta.get("model"),
                "dim": index.meta.get("dim"),
                "strategy": index.meta.get("strategy"),
                "chunk_count": index.meta.get("chunk_count"),
            },
        }

    rewrites: dict[str, dict[str, Any]] = {}
    print("Переформулировка 10 вопросов...", flush=True)
    for spec in questions:
        qid = spec["id"]
        messages = build_rewrite_messages(spec["question"])
        raw = chat.complete(messages)
        rewritten = parse_rewrite(raw, spec["question"])
        rewrites[qid] = {
            "original": spec["question"],
            "rewritten": rewritten,
            "raw": raw,
            "request": payload_for_print(chat.last_payload),
        }
        print(f"  {qid}: {rewritten}", flush=True)
        _pause()

    retrieval_rows: dict[str, dict[str, dict[str, Any]]] = {
        condition_key(index_name, mode): {} for index_name in INDEX_NAMES for mode in SEARCH_MODES
    }
    print("Оценка поиска (4 стратегии × 2 индекса)...", flush=True)
    for spec in questions:
        qid = spec["id"]
        rewritten = rewrites[qid]["rewritten"]
        for index_name in INDEX_NAMES:
            retriever = retrievers[index_name]
            for mode in SEARCH_MODES:
                result = retriever.retrieve(
                    spec["question"],
                    rewritten_query=rewritten if mode == "rewrite" else None,
                    mode=mode,
                )
                scored = evaluate_retrieval(result.hits, spec)
                retrieval_rows[condition_key(index_name, mode)][qid] = {
                    **scored,
                    "search_query": result.search_query,
                    "rewritten_query": result.rewritten_query,
                    "dropped": result.dropped,
                    "hits": slim_hits(result.hits),
                }
        found_bits = []
        for index_name in INDEX_NAMES:
            for mode in SEARCH_MODES:
                cell = retrieval_rows[condition_key(index_name, mode)][qid]
                found_bits.append(("+" if cell["chunk_found"] else "-") + mode[0] + index_name[0])
        print(f"  {qid}: {' '.join(found_bits)}", flush=True)

    generation_rows: dict[str, dict[str, dict[str, Any]]] = {
        condition_key(index_name, mode): {} for index_name in INDEX_NAMES for mode in GENERATION_MODES
    }
    print("Генерация ответов (вектор и полный пайплайн, оба индекса)...", flush=True)
    for spec in questions:
        qid = spec["id"]
        rewritten = rewrites[qid]["rewritten"]
        for index_name in INDEX_NAMES:
            retriever = retrievers[index_name]
            for mode in GENERATION_MODES:
                result = retriever.retrieve(
                    spec["question"],
                    rewritten_query=rewritten if mode == "full" else None,
                    mode=mode,
                )
                messages = build_rag_messages(spec["question"], result.hits)
                answer = chat.complete(messages)
                scored = evaluate_answer(answer, result.hits, spec)
                generation_rows[condition_key(index_name, mode)][qid] = {
                    **scored,
                    "search_query": result.search_query,
                    "rewritten_query": result.rewritten_query,
                    "dropped": result.dropped,
                    "hits": slim_hits(result.hits),
                    "answer": answer,
                    "request": payload_for_print(chat.last_payload),
                }
                print(
                    f"  {qid} {index_name}/{mode}: "
                    f"{'верно' if scored['correct'] else 'нет'}, "
                    f"чанк {'найден' if scored['chunk_found'] else 'не найден'}"
                    + (f", {scored['error_label']}" if scored["error_label"] else ""),
                    flush=True,
                )
                _pause()

    retrieval_summary = {
        key: summarize_retrieval(list(rows.values())) for key, rows in retrieval_rows.items()
    }
    generation_summary = {
        key: summarize_generation(list(rows.values())) for key, rows in generation_rows.items()
    }
    winner = choose_winner(retrieval_summary)
    from settings import BM25_B, BM25_K1, IDENTIFIER_WEIGHT, OVERLAP_WEIGHT

    built = now_moscow()
    payload = {
        "built_at": built,
        "timezone": "Europe/Moscow",
        "chat_model": model or CHAT_MODEL or DEFAULT_CHAT_MODEL,
        "embedding_model": embedder.model_name,
        "embedding_dim": getattr(embedder, "dim", None),
        "parameters": {
            "k_before": TOP_K_BEFORE,
            "k_after": TOP_K_AFTER,
            "score_threshold": SCORE_THRESHOLD,
            "rrf_k": RRF_K,
            "bm25_k1": BM25_K1,
            "bm25_b": BM25_B,
            "lexical_k": LEXICAL_K,
            "lexical_keep_ratio": LEXICAL_KEEP_RATIO,
            "lexical_keep_rank": LEXICAL_KEEP_RANK,
            "lexical_quota": LEXICAL_QUOTA,
            "identifier_lookahead": IDENTIFIER_LOOKAHEAD,
            "full_cap": TOP_K_FULL_CAP,
            "overlap_weight": OVERLAP_WEIGHT,
            "identifier_weight": IDENTIFIER_WEIGHT,
        },
        "indexes": index_meta,
        "rewrites": rewrites,
        "retrieval": retrieval_rows,
        "retrieval_summary": retrieval_summary,
        "generation": generation_rows,
        "generation_summary": generation_summary,
        "chunking_winner": winner,
        "questions": questions,
    }
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_report(payload)
    print("\nСводка поиска:", flush=True)
    for index_name in INDEX_NAMES:
        for mode in SEARCH_MODES:
            item = retrieval_summary[condition_key(index_name, mode)]
            print(
                f"  {index_name}/{mode}: чанк {item['chunk_found']}/10, "
                f"мусор сумма {item['junk_sum']}, среднее {item['junk_mean']}",
                flush=True,
            )
    if winner["winner"] == "tie":
        print("Нарезка: ничья.", flush=True)
    else:
        print(f"Выиграла нарезка: {winner['winner']}.", flush=True)
    print(f"Записаны {RUNS_PATH.name} и {REPORT_PATH.name}.", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
