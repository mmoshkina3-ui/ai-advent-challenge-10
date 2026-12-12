"""Шаблоны дня 29 поверх текста дня 28.

Базовый шаблон - это build_messages дня 28, его текст здесь не скопирован.
Остальные три собираются из того же текста или из короткой замены.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable, Iterator

TEMPLATES = ("base", "short", "fewshot", "norefuse")

FEWSHOT_ADDENDUM = (
    "Пример формата. Это не фрагмент корпуса, факты из примера в ответ не копируй.\n"
    "Фрагмент-образец: [chunk_id=example:demo:0001 source=example/demo.md section=Образец]\n"
    "В журнале стенда записан код DEMO-FORMAT-17.\n"
    "Вопрос-образец: Какой код записан в журнале стенда?\n"
    '{"answer":"В журнале стенда записан код DEMO-FORMAT-17.","unknown":false,'
    '"sources":[{"source":"example/demo.md","section":"Образец","chunk_id":"example:demo:0001"}],'
    '"quotes":[{"text":"код DEMO-FORMAT-17","chunk_id":"example:demo:0001","source":"example/demo.md"}]}\n'
    "Для настоящего вопроса бери source, section и chunk_id только из фрагментов ниже."
)

NOREFUSE_ADDENDUM = (
    "Если ответ есть во фрагментах, отказ запрещён: ставь unknown=false, даже если вопрос длинный. "
    "Сначала найди во фрагменте дословную строку с фактом, скопируй её в quotes[].text и только потом пиши answer. "
    "Слова «Не знаю» пиши лишь когда ни один фрагмент не содержит факта."
)

NOREFUSE_RETRY = " Если факт есть во фрагменте, не ставь unknown=true."


def short_messages(question: str, context: str, strategy: str) -> list[dict[str, str]]:
    system = (
        "Ответь одним JSON: answer (строка), unknown (true или false), "
        "sources (список объектов source, section, chunk_id), "
        "quotes (список объектов text, chunk_id, source). "
        "text цитаты копируй дословно из фрагмента. "
        "unknown=true и ответ со словами «Не знаю» ставь только если факта в фрагментах нет."
    )
    user = f"Стратегия контекста: {strategy}.\n\n{context}\n\nВопрос: {question}\nВерни JSON."
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def messages_for(
    template_id: str,
    question: str,
    context: str,
    strategy: str,
    base_builder: Callable[[str, str, str], list[dict[str, str]]],
) -> list[dict[str, str]]:
    if template_id not in TEMPLATES:
        raise ValueError(f"Неизвестный шаблон: {template_id}")
    if template_id == "base":
        return base_builder(question, context, strategy)
    if template_id == "short":
        return short_messages(question, context, strategy)
    base = base_builder(question, context, strategy)
    system = str(base[0]["content"])
    user = str(base[1]["content"])
    if template_id == "fewshot":
        system = system + "\n\n" + FEWSHOT_ADDENDUM
    else:
        system = system + "\n\n" + NOREFUSE_ADDENDUM
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def retry_for(template_id: str, errors: list[str], base_retry: Callable[[list[str]], str]) -> str:
    text = base_retry(errors)
    if template_id == "norefuse":
        return text + NOREFUSE_RETRY
    return text


@contextmanager
def applied_template(agent_module: Any, template_id: str) -> Iterator[None]:
    """Подменяет сборку сообщений в агенте дня 28 на время одного варианта."""
    if template_id not in TEMPLATES:
        raise ValueError(f"Неизвестный шаблон: {template_id}")
    original_build = agent_module.build_messages
    original_retry = agent_module.retry_note

    def build(question: str, context: str, strategy: str) -> list[dict[str, str]]:
        return messages_for(template_id, question, context, strategy, original_build)

    def retry(errors: list[str]) -> str:
        return retry_for(template_id, errors, original_retry)

    agent_module.build_messages = build
    agent_module.retry_note = retry
    try:
        yield
    finally:
        agent_module.build_messages = original_build
        agent_module.retry_note = original_retry
