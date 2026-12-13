"""Тексты новых способов. Ожидаемых ответов и фактов корпуса здесь нет.

Вопрос и фрагменты подставляются снаружи. Пример с кодом из корпуса не используется.
"""

from __future__ import annotations

PLAIN_SYSTEM = (
    "Ты отвечаешь только по переданным фрагментам. "
    "Напиши короткий ответ обычным текстом, без JSON и без списка источников. "
    "Имена, коды, маркеры и числа копируй дословно из фрагмента. "
    "Если во фрагментах нет факта, с которого можно ответить, "
    "начни ответ со слов «Не знаю» и не добавляй догадку."
)

QUOTE_SYSTEM = (
    "На этом шаге нужно только скопировать цитату. "
    "Найди во фрагментах дословный кусок, по которому можно ответить на вопрос. "
    "Верни только этот кусок, теми же символами, без JSON и без пояснения. "
    "Если такого куска нет, верни ровно НЕТ_ЦИТАТЫ."
)

QUOTE_RETRY = (
    "Предыдущий текст не найден дословно ни в одном фрагменте. "
    "Скопируй кусок символ в символ из текста фрагмента или верни ровно НЕТ_ЦИТАТЫ. "
    "Не пересказывай и не отвечай на вопрос."
)

ANSWER_SYSTEM = (
    "Ответь на вопрос только по одной цитате ниже. "
    "Не добавляй фактов, которых в цитате нет. "
    "Ответ обычным текстом, без JSON. "
    "Если в цитате нет ответа, начни со слов «Не знаю»."
)

REFUSAL_RETRY = (
    "Предыдущий ответ - отказ. Фрагменты выше уже есть в запросе. Перечитай их. "
    "Если факт для вопроса написан во фрагменте, поставь unknown=false, "
    "скопируй дословную строку в quotes[].text и по ней напиши answer. "
    "Если факта нет ни в одном фрагменте, оставь отказ: unknown=true, "
    "answer начинается с «Не знаю», sources и quotes пустые. "
    "Не добавляй фактов, которых нет во фрагментах."
)


def plain_messages(question: str, context: str) -> list[dict[str, str]]:
    user = f"Фрагменты:\n\n{context}\n\nВопрос: {question}\n\nОтвет обычным текстом."
    return [
        {"role": "system", "content": PLAIN_SYSTEM},
        {"role": "user", "content": user},
    ]


def quote_messages(question: str, context: str) -> list[dict[str, str]]:
    user = f"Фрагменты:\n\n{context}\n\nВопрос: {question}\n\nДословная цитата или НЕТ_ЦИТАТЫ."
    return [
        {"role": "system", "content": QUOTE_SYSTEM},
        {"role": "user", "content": user},
    ]


def quote_retry_messages(question: str, context: str, previous: str) -> list[dict[str, str]]:
    messages = quote_messages(question, context)
    messages.append({"role": "assistant", "content": (previous or "")[:1500]})
    messages.append({"role": "user", "content": QUOTE_RETRY})
    return messages


def answer_from_quote_messages(question: str, quote: str, hit: dict) -> list[dict[str, str]]:
    user = (
        f"Вопрос: {question}\n\n"
        f"Цитата из фрагмента chunk_id={hit.get('chunk_id') or ''} "
        f"source={hit.get('source') or ''} section={hit.get('section') or ''}:\n"
        f"{quote}\n\n"
        "Ответ:"
    )
    return [
        {"role": "system", "content": ANSWER_SYSTEM},
        {"role": "user", "content": user},
    ]
