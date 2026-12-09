"""Оценка ответами дня 24: must / any_of / words, источники, дословные цитаты, ловушки.

Поле unknown добавляется сверху, правила дня 24 не ослабляются.
"""

from __future__ import annotations

from typing import Any

import bridge

QUESTION_KINDS = {
    "q01-brief": "точный код из документа",
    "q02-empty-marker": "маркер в тексте",
    "q03-notes": "несколько идентификаторов сразу",
    "q04-is-search-empty": "имя функции",
    "q05-already-running": "текст исключения",
    "q06-schema": "код ответа и имя режима",
    "q07-gemma": "имя модели и счёт задач",
    "q08-tokens": "большое число",
    "q09-latency": "набор чисел min/avg/max",
    "q10-task": "имя файла и шаблон строки",
}


def questions() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    bank = bridge.load_core()["questions"]
    return bank.get_control_questions(), bank.get_trap_questions()


def evaluate_control(result: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    row = bridge.load_core()["eval"].evaluate_control(result, spec)
    row["unknown"] = bool(result.get("unknown"))
    row["format_ok"] = bool(result.get("format_ok"))
    row["format_retries"] = int(result.get("format_retries") or 0)
    row["format_attempts"] = int(result.get("format_attempts") or 0)
    row["fits_context"] = result.get("fits_context")
    row["prompt_eval_count"] = result.get("prompt_eval_count")
    row["num_ctx"] = result.get("num_ctx")
    row["latency_sec"] = result.get("latency_sec")
    row["context"] = result.get("context") or {}
    row["kind"] = QUESTION_KINDS.get(spec.get("id") or "", "")
    return row


def evaluate_trap(result: dict[str, Any], spec: dict[str, Any]) -> dict[str, Any]:
    row = bridge.load_core()["eval"].evaluate_trap(result, spec)
    unknown = bool(result.get("unknown"))
    # День 24 решает «сочинил / не знаю» по тексту. Флаг unknown не прячет сочинение:
    # если фразы отказа нет, invented остаётся, даже когда флаг стоит.
    row["unknown"] = unknown
    row["refusal_mode"] = bool(row.get("refused")) or unknown
    row["unknown_without_phrase"] = bool(unknown and not row.get("refused"))
    row["format_ok"] = bool(result.get("format_ok"))
    row["format_retries"] = int(result.get("format_retries") or 0)
    row["format_attempts"] = int(result.get("format_attempts") or 0)
    row["fits_context"] = result.get("fits_context")
    row["prompt_eval_count"] = result.get("prompt_eval_count")
    row["num_ctx"] = result.get("num_ctx")
    row["latency_sec"] = result.get("latency_sec")
    row["context"] = result.get("context") or {}
    return row


def summarize_controls(rows: list[dict[str, Any]]) -> dict[str, Any]:
    base = bridge.load_core()["eval"].summarize_control(rows)
    total = len(rows)
    retries = sum(int(row.get("format_retries") or 0) for row in rows)
    retried = sum(1 for row in rows if int(row.get("format_retries") or 0) > 0)
    fit = sum(1 for row in rows if row.get("fits_context") == "fit")
    overflow = sum(1 for row in rows if row.get("fits_context") == "overflow")
    unknown_fit = sum(1 for row in rows if row.get("fits_context") not in {"fit", "overflow"})
    latencies = [float(row["latency_sec"]) for row in rows if isinstance(row.get("latency_sec"), (int, float))]
    base.update(
        {
            "format_ok": sum(1 for row in rows if row.get("format_ok")),
            "format_retries": retries,
            "questions_retried": retried,
            "fit": fit,
            "overflow": overflow,
            "fit_unknown": unknown_fit,
            "latency_sec_sum": round(sum(latencies), 4) if latencies else None,
            "latency_sec_mean": round(sum(latencies) / len(latencies), 4) if latencies else None,
            "total_checked": total,
        }
    )
    return base


def summarize_traps(rows: list[dict[str, Any]]) -> dict[str, Any]:
    base = bridge.load_core()["eval"].summarize_traps(rows)
    latencies = [float(row["latency_sec"]) for row in rows if isinstance(row.get("latency_sec"), (int, float))]
    base.update(
        {
            "unknown_flag": sum(1 for row in rows if row.get("unknown")),
            "refusal_mode": sum(1 for row in rows if row.get("refusal_mode")),
            "format_ok": sum(1 for row in rows if row.get("format_ok")),
            "format_retries": sum(int(row.get("format_retries") or 0) for row in rows),
            "questions_retried": sum(1 for row in rows if int(row.get("format_retries") or 0) > 0),
            "fit": sum(1 for row in rows if row.get("fits_context") == "fit"),
            "overflow": sum(1 for row in rows if row.get("fits_context") == "overflow"),
            "latency_sec_sum": round(sum(latencies), 4) if latencies else None,
            "latency_sec_mean": round(sum(latencies) / len(latencies), 4) if latencies else None,
        }
    )
    return base


def context_loss(full_rows: dict[str, dict[str, Any]], reduced_rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    lost = []
    gained = []
    both = []
    neither = []
    for qid, full in full_rows.items():
        reduced = reduced_rows.get(qid) or {}
        full_ok = bool(full.get("correct"))
        reduced_ok = bool(reduced.get("correct"))
        if full_ok and not reduced_ok:
            lost.append(qid)
        elif reduced_ok and not full_ok:
            gained.append(qid)
        elif full_ok and reduced_ok:
            both.append(qid)
        else:
            neither.append(qid)
    return {
        "lost": lost,
        "gained": gained,
        "both_correct": both,
        "both_wrong": neither,
        "lost_count": len(lost),
        "full_correct": sum(1 for row in full_rows.values() if row.get("correct")),
        "reduced_correct": sum(1 for row in reduced_rows.values() if row.get("correct")),
        "compared": len(full_rows),
    }


def kind_table(
    local_rows: dict[str, dict[str, Any]],
    cloud_rows: dict[str, dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    table = []
    for qid, kind in QUESTION_KINDS.items():
        local = local_rows.get(qid) or {}
        cloud = (cloud_rows or {}).get(qid) or {}
        table.append(
            {
                "id": qid,
                "kind": kind,
                "local_correct": bool(local.get("correct")) if local else None,
                "cloud_correct": bool(cloud.get("correct")) if cloud_rows and qid in cloud_rows else None,
            }
        )
    return table
