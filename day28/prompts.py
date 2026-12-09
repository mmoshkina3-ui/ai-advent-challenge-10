"""Тексты запроса к модели. Одинаковые для локальной Ollama и для облачного сравнения."""

from __future__ import annotations

SYSTEM_GROUNDED = (
    "Ты отвечаешь только по переданным фрагментам документов. "
    "Верни строго один JSON-объект с полями answer, unknown, sources и quotes. "
    "sources: список объектов с полями source, section, chunk_id. "
    "quotes: список объектов с полями text, chunk_id, source. "
    "Поле unknown: true, если во фрагментах нет ответа на вопрос, иначе false. "
    "Если unknown=true, answer начинается со слов «Не знаю», sources и quotes пустые, "
    "значение не выдумывай. "
    "Если unknown=false, quotes[].text копируй дословно из текста фрагмента: "
    "те же символы, без пересказа и без многоточия в середине. "
    "source, section и chunk_id бери из заголовка того же фрагмента. "
    "Точные имена, маркеры, коды и числа в answer копируй дословно."
)


def build_messages(question: str, context: str, strategy: str) -> list[dict[str, str]]:
    user = (
        "Ниже фрагменты документов. Это подготовленный контекст, стратегия: "
        f"{strategy}. Цитату можно брать только из текста под заголовком чанка, "
        "не из самой строки заголовка.\n\n"
        f"{context}\n\n"
        f"Вопрос: {question}\n\n"
        "Верни JSON вида "
        '{"answer": "...", "unknown": false, '
        '"sources": [{"source": "...", "section": "...", "chunk_id": "..."}], '
        '"quotes": [{"text": "...", "chunk_id": "...", "source": "..."}]}. '
        "Если ответа во фрагментах нет, поставь unknown=true и начни answer со слов «Не знаю»."
    )
    return [
        {"role": "system", "content": SYSTEM_GROUNDED},
        {"role": "user", "content": user},
    ]


def retry_note(errors: list[str]) -> str:
    detail = "; ".join(errors[:8])
    return (
        "Предыдущий JSON отклонён проверкой: "
        + detail
        + ". Верни один исправленный JSON. "
        "Цитаты копируй дословно из текста фрагментов, chunk_id бери из заголовка. "
        "Если ответа нет, unknown=true и answer начинается с «Не знаю»."
    )
