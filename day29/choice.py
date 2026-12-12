"""Правило выбора конфигурации. Считается по уже записанным строкам, модель не вызывается.

Порядок ступеней зафиксирован и не зависит от того, какой вариант оказался быстрее на прогоне:

1. Больше верных ответов из 10.
2. Вариант, чей пик памяти выше потолка RAM_CAP_BYTES, в выбор не входит.
3. При равном числе верных остаётся меньший пик RSS (если его нет, size из /api/ps).
   Разница не больше RAM_TIE_RATIO считается ничьей.
4. Среди оставшихся выше скорость eval_count/eval_duration.
   Разница не больше SPEED_TIE_RATIO считается ничьей.
5. Затем меньше медианное время до первого токена.
   Разница не больше TTFT_TIE_RATIO считается ничьей.
6. Если ничья сохранилась, берётся более ранний вариант в settings.VARIANTS.
"""

from __future__ import annotations

from typing import Any

from metrics import cap_bytes, format_bytes, format_seconds, format_tps, memory_bytes
from settings import (
    QUESTIONS,
    RAM_CAP_BYTES,
    RAM_TIE_RATIO,
    SPEED_TIE_RATIO,
    TTFT_TIE_RATIO,
    VARIANTS,
)


def _order(vid: str) -> int:
    for index, item in enumerate(VARIANTS):
        if item["id"] == vid:
            return index
    return len(VARIANTS)


def _ids(rows: list[dict[str, Any]]) -> str:
    return ", ".join(str(row.get("id") or "") for row in rows)


def choose(rows: list[dict[str, Any]], *, default_ids: list[str] | None = None) -> dict[str, Any]:
    """Возвращает id победителя, текст обоснования и флаг предварительного выбора."""
    expected = list(default_ids or [])
    ok_ids = {str(row.get("id")) for row in rows if row.get("status") == "ok"}
    provisional = bool(expected) and any(vid not in ok_ids for vid in expected)
    steps: list[str] = []
    if provisional:
        missing = [vid for vid in expected if vid not in ok_ids]
        steps.append(
            "Набор неполный, выбор предварительный. Ещё нет успешного прогона: " + ", ".join(missing) + "."
        )

    eligible: list[dict[str, Any]] = []
    for row in rows:
        if row.get("status") != "ok":
            continue
        correct = row.get("correct")
        total = row.get("total")
        if not isinstance(correct, int) or isinstance(correct, bool):
            continue
        if total != QUESTIONS:
            continue
        used = cap_bytes(row)
        if used is not None and used > RAM_CAP_BYTES:
            steps.append(
                f"{row.get('id')} отложен: память {format_bytes(used)} выше потолка {format_bytes(RAM_CAP_BYTES)}."
            )
            continue
        eligible.append(row)

    if not eligible:
        steps.append("Нет варианта, который завершил 10 вопросов и уложился в потолок памяти.")
        return {"id": None, "provisional": provisional, "reason": " ".join(steps), "steps": steps}

    best = max(int(row["correct"]) for row in eligible)
    pool = [row for row in eligible if int(row["correct"]) == best]
    steps.append(f"Максимум верных ответов: {best} из {QUESTIONS}. В пуле: {_ids(pool)}.")

    pool = _shrink_memory(pool, steps)
    pool = _shrink_speed(pool, steps)
    pool = _shrink_ttft(pool, steps)
    pool = sorted(pool, key=lambda row: _order(str(row.get("id") or "")))
    winner = pool[0]
    steps.append(
        "Выбран "
        f"{winner.get('id')}: модель {winner.get('model')}, квантование {winner.get('quant')}, "
        f"окно {winner.get('num_ctx')}, шаблон {winner.get('template')}. "
        f"Верных {winner.get('correct')} из {QUESTIONS}, память {format_bytes(memory_bytes(winner))}, "
        f"скорость {format_tps(winner.get('tokens_per_second'))}, "
        f"до первого токена {format_seconds(winner.get('ttft_sec'))}."
    )
    return {"id": winner.get("id"), "provisional": provisional, "reason": " ".join(steps), "steps": steps}


def _shrink_memory(pool: list[dict[str, Any]], steps: list[str]) -> list[dict[str, Any]]:
    if len(pool) < 2:
        return pool
    known = [(row, memory_bytes(row)) for row in pool]
    numbers = [value for _row, value in known if value is not None]
    if not numbers:
        steps.append("Память в пуле не измерена, ступень RAM пропущена.")
        return pool
    least = min(numbers)
    limit = least * (1 + RAM_TIE_RATIO)
    kept = [row for row, value in known if value is not None and value <= limit]
    dropped = [str(row.get("id")) for row, value in known if row not in kept]
    if dropped:
        steps.append(
            f"По памяти отсеяны {', '.join(dropped)}: пик выше минимального "
            f"{format_bytes(least)} больше чем на {int(RAM_TIE_RATIO * 100)}%."
        )
    return kept or pool


def _shrink_speed(pool: list[dict[str, Any]], steps: list[str]) -> list[dict[str, Any]]:
    if len(pool) < 2:
        return pool
    known: list[tuple[dict[str, Any], float]] = []
    for row in pool:
        speed = row.get("tokens_per_second")
        if isinstance(speed, (int, float)) and not isinstance(speed, bool) and speed > 0:
            known.append((row, float(speed)))
    if not known:
        steps.append("Скорость в пуле не измерена, ступень ток/с пропущена.")
        return pool
    best = max(speed for _row, speed in known)
    floor = best * (1 - SPEED_TIE_RATIO)
    kept = [row for row, speed in known if speed >= floor]
    dropped = [str(row.get("id")) for row in pool if row not in kept]
    if dropped:
        steps.append(
            f"По скорости отсеяны {', '.join(dropped)}: медленнее лидера "
            f"{format_tps(best)} больше чем на {int(SPEED_TIE_RATIO * 100)}%."
        )
    return kept or pool


def _shrink_ttft(pool: list[dict[str, Any]], steps: list[str]) -> list[dict[str, Any]]:
    if len(pool) < 2:
        return pool
    known: list[tuple[dict[str, Any], float]] = []
    for row in pool:
        ttft = row.get("ttft_sec")
        if isinstance(ttft, (int, float)) and not isinstance(ttft, bool) and ttft >= 0:
            known.append((row, float(ttft)))
    if not known:
        steps.append("Время до первого токена в пуле не измерено, ступень пропущена.")
        return pool
    best = min(value for _row, value in known)
    limit = best * (1 + TTFT_TIE_RATIO)
    kept = [row for row, value in known if value <= limit]
    dropped = [str(row.get("id")) for row in pool if row not in kept]
    if dropped:
        steps.append(
            f"По времени до первого токена отсеяны {', '.join(dropped)}: медленнее "
            f"{format_seconds(best)} больше чем на {int(TTFT_TIE_RATIO * 100)}%."
        )
    return kept or pool
