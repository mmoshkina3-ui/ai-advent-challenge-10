"""Стоимость deepseek-flash по тарифу дней 5 и 8.

Живой прогон подставляет usage из ответа API.
Запросы, которые в облако не ушли, оцениваются отдельно и так и помечаются.
Приватный текст ради оценки в облако не отправляется.
"""

from __future__ import annotations

from typing import Any

from settings import CHARS_PER_TOKEN_ESTIMATE, PRICE_HIT, PRICE_MISS, PRICE_OUT, PRICE_SOURCE


def cost_usd(usage: dict[str, Any] | None) -> float | None:
    """Реальная цена вызова. None, если usage нет: ноль тут был бы выдумкой."""
    if not isinstance(usage, dict) or not usage:
        return None
    prompt = int(usage.get("prompt_tokens") or 0)
    hit = usage.get("prompt_cache_hit_tokens")
    miss = usage.get("prompt_cache_miss_tokens")
    if not isinstance(hit, int) or not isinstance(miss, int):
        details = usage.get("prompt_tokens_details") or {}
        hit = int(details.get("cached_tokens") or 0) if isinstance(details, dict) else 0
        miss = max(prompt - hit, 0)
    answer = int(usage.get("completion_tokens") or 0)
    return hit * PRICE_HIT + miss * PRICE_MISS + answer * PRICE_OUT


def estimate_prompt_tokens(chars: int) -> int:
    if chars <= 0:
        return 0
    return max(1, chars // CHARS_PER_TOKEN_ESTIMATE)


def estimate_cost_usd(prompt_chars: int, output_tokens: int | None) -> dict[str, Any]:
    """Оценка, не счёт API. Все токены запроса считаются промахом кэша.

    Выход берётся из eval_count локальной модели, если он есть.
    Если его нет, цена выхода в оценку не входит и это записано в поле.
    """
    prompt_tokens = estimate_prompt_tokens(prompt_chars)
    output = output_tokens if isinstance(output_tokens, int) and output_tokens >= 0 else None
    output_part = 0 if output is None else output
    usd = prompt_tokens * PRICE_MISS + output_part * PRICE_OUT
    return {
        "kind": "estimate",
        "prompt_tokens": prompt_tokens,
        "output_tokens": output,
        "output_measured": output is not None,
        "usd": usd,
        "chars_per_token": CHARS_PER_TOKEN_ESTIMATE,
        "source": PRICE_SOURCE,
    }


def money(value: float | None) -> str:
    if value is None:
        return "нет числа"
    return f"${value:.8f}"


def summarize_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    local_only = [row for row in rows if not row.get("cloud_called")]
    cloud_rows = [row for row in rows if row.get("cloud_called")]

    def _sum(items: list[dict[str, Any]], field: str) -> float | None:
        if any(not isinstance(item.get(field), (int, float)) for item in items):
            return None
        return float(sum(item[field] for item in items))

    actual = _sum(cloud_rows, "cloud_cost_usd")
    estimate = _sum(local_only, "estimate_cost_usd")
    all_cloud = None
    savings = None
    if actual is not None and estimate is not None:
        all_cloud = actual + estimate
        savings = estimate
    return {
        "total": len(rows),
        "local_only": len(local_only),
        "cloud": len(cloud_rows),
        "escalated": sum(1 for row in rows if row.get("local_called") and row.get("cloud_called")),
        "cloud_direct": sum(1 for row in rows if row.get("cloud_called") and not row.get("local_called")),
        "stayed_requests": len(local_only),
        "stayed_chars": sum(int(row.get("stayed_chars") or 0) for row in local_only),
        "stayed_bytes": sum(int(row.get("stayed_bytes") or 0) for row in local_only),
        "actual_usd": actual,
        "estimate_usd": estimate,
        "all_cloud_usd": all_cloud,
        "savings_usd": savings,
        "price_source": PRICE_SOURCE,
    }
