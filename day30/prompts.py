"""Текст запроса к модели. Здесь нет правила локально/облако.

Один и тот же текст уходит и в Ollama, и в DeepSeek.
Куда его послать, решает policy.py до вызова модели.
"""

from __future__ import annotations

SYSTEM = (
    "Ты отвечаешь по переданному вопросу и фрагментам. "
    "Верни один JSON-объект с полями answer, unknown, sources и quotes. "
    "sources: список объектов с полями source, section, chunk_id. "
    "quotes: список объектов с полями text, chunk_id, source. "
    "Поле unknown равно true, если во фрагментах и в вопросе нет ответа, иначе false. "
    "Если unknown=true, answer начинается со слов «Не знаю», списки sources и quotes пустые. "
    "Если unknown=false и фрагменты переданы, quotes[].text копируй дословно из фрагмента. "
    "source, section и chunk_id бери из заголовка того же фрагмента. "
    "Для арифметики запиши число в answer, sources и quotes оставь пустыми, unknown=false. "
    "Личные данные из вопроса в answer не копируй."
)


def format_hits(hits: list[dict]) -> str:
    blocks: list[str] = []
    for hit in hits:
        text = str(hit.get("text") or hit.get("preview") or "").strip()
        if not text:
            continue
        blocks.append(
            "source: {source}\nsection: {section}\nchunk_id: {chunk_id}\n{text}".format(
                source=hit.get("source") or "",
                section=hit.get("section") or "",
                chunk_id=hit.get("chunk_id") or "",
                text=text,
            )
        )
    return "\n\n".join(blocks)


def build_messages(question: str, context: str, *, math: bool) -> list[dict[str, str]]:
    if math:
        user = (
            "Посчитай и верни JSON. sources и quotes оставь пустыми.\n\n"
            f"Вопрос: {question}"
        )
    elif context.strip():
        user = (
            "Ниже фрагменты. Цитату можно брать только из текста под заголовком, "
            "не из строки заголовка.\n\n"
            f"{context}\n\n"
            f"Вопрос: {question}\n\n"
            "Если ответа во фрагментах нет, поставь unknown=true и начни answer со слов «Не знаю»."
        )
    else:
        user = (
            "Фрагментов нет.\n\n"
            f"Вопрос: {question}\n\n"
            "Если в самом вопросе нет готового ответа, поставь unknown=true и начни answer со слов «Не знаю»."
        )
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": user},
    ]
