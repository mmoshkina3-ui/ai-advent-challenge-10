"""Тексты запросов дня 26. Три разные сложности и длинный контекст."""

from __future__ import annotations

NEEDLE = "КВАНТОФОН"

FILLER = "Строка журнала {n}: полка закрыта до полуночи, читальный зал пуст. "

PROMPTS = (
    {
        "id": "short",
        "title": "Короткий факт",
        "complexity": "short",
        "text": "Столица Франции? Ответь одним словом.",
    },
    {
        "id": "reason",
        "title": "Короткое рассуждение",
        "complexity": "medium",
        "text": (
            "У Маши 8 тетрадей. Она отдала 3 Пете и купила ещё 6. "
            "Сколько тетрадей стало у Маши? Кратко напиши шаги и последней строкой итог."
        ),
    },
    {
        "id": "long-gen",
        "title": "Длинный ответ",
        "complexity": "long_generation",
        "text": (
            "Объясни простыми словами, как устроена локальная языковая модель: "
            "что такое веса, контекст и токены. Пиши связным текстом, без списков."
        ),
    },
)


def prompt_by_id(prompt_id: str) -> dict[str, str]:
    for item in PROMPTS:
        if item["id"] == prompt_id:
            return item
    raise KeyError(prompt_id)


def chars_for_tokens(tokens: int, chars_per_token: int = 3) -> int:
    """Грубая оценка длины текста. Настоящее число токенов берёт API модели."""
    if tokens < 1:
        raise ValueError("tokens must be positive")
    if chars_per_token < 1:
        raise ValueError("chars_per_token must be positive")
    return tokens * chars_per_token


def build_long_prompt(target_chars: int, needle: str = NEEDLE) -> str:
    """Длинный текст с секретным словом в конце, чтобы обрезка начала его не съела."""
    if target_chars < 1:
        raise ValueError("target_chars must be positive")
    tail = (
        f"Секретное слово: {needle}.\n"
        "Какое секретное слово записано в строке перед этим вопросом? "
        "Ответь одним словом."
    )
    parts: list[str] = []
    number = 1
    while True:
        parts.append(FILLER.format(n=number))
        number += 1
        if len("".join(parts)) + len(tail) >= target_chars:
            break
        if number > 200_000:
            break
    return "".join(parts) + tail


def needle_hit(answer: str, needle: str = NEEDLE) -> bool:
    return needle.casefold() in (answer or "").casefold()
