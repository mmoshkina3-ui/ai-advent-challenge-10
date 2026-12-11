"""Правило выбора модели. Считается здесь, в промпт модели не кладётся.

Порядок такой:
1. Есть личные или внутренние данные: только локальная модель.
   Провал проверки облако не открывает.
2. Сети нет или включён офлайн: только локальная модель.
   Если запрос длинный, сложный или проверка не прошла, пользователь видит,
   что облако было бы нужно.
3. Запрос длинный или сложный, данных личных нет, сеть есть: сразу облако.
4. Иначе: сначала локальная модель. Не прошла проверка: тот же запрос в облако.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from privacy import detect_private
from settings import COMPLEX_MIN_SCORE, LONG_CHARS

# Баллы сложности. Один такой маркер или два вопросительных знака уже порог.
COMPLEX_MARKERS = (
    "сравни",
    "сравните",
    "сопоставь",
    "сопоставьте",
    "объясни разницу",
    "проанализируй",
    "разбери по пунктам",
)

ROUTE_TEXT = {
    "local_then_cloud": "Сначала локальная модель. В облако запрос уйдёт только если проверка не пройдёт.",
    "cloud_direct": "Сразу облако: запрос длинный или сложный, личных данных нет, сеть есть.",
    "local_only": "Только локальная модель: в запросе личные или внутренние данные.",
    "local_only_offline": "Только локальная модель: сейчас офлайн, облако недоступно.",
}

MODE_ONLINE = (
    "Режим: онлайн. Простые запросы идут в локальную модель. "
    "Если проверка не проходит, запрос уходит в облако через этот сервер. "
    "Длинные и сложные запросы без личных данных идут в облако сразу. "
    "Ключ облака в страницу не подставляется."
)
MODE_OFFLINE = (
    "Режим: офлайн. Сети до облака нет или офлайн включён вручную. "
    "Приложение отвечает только локальной моделью. "
    "Если для запроса было нужно облако, это будет написано рядом с ответом."
)
MODE_NO_KEY = (
    "Режим: только локальная модель. Ключ облака на сервере не найден, поэтому облако не вызывается."
)


@dataclass(frozen=True)
class Decision:
    plan: str
    reason: str
    private: bool
    long: bool
    complex: bool
    network_up: bool
    cloud_allowed: bool
    would_prefer_cloud: bool
    complexity_score: int
    complexity_reasons: tuple[str, ...]
    private_hits: tuple[str, ...]

    @property
    def route_text(self) -> str:
        return ROUTE_TEXT[self.plan]


def _fold(text: str) -> str:
    return (text or "").lower().replace("ё", "е")


def complexity(text: str) -> tuple[int, list[str]]:
    """Баллы сложности по форме запроса. Модель это не оценивает."""
    raw = text or ""
    score = 0
    reasons: list[str] = []
    questions = raw.count("?")
    if questions >= 2:
        score += 2
        reasons.append(f"вопросов: {questions}")
    folded = _fold(raw)
    for marker in COMPLEX_MARKERS:
        if marker in folded:
            score += 2
            reasons.append(marker)
            break
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9\-]+", raw)
    if len(words) >= 90:
        score += 1
        reasons.append("длинная формулировка")
    return score, reasons


def is_long(text: str) -> bool:
    return len(text or "") >= LONG_CHARS


def is_complex(text: str) -> bool:
    score, _reasons = complexity(text)
    return score >= COMPLEX_MIN_SCORE


def decide(text: str, *, network_up: bool) -> Decision:
    hits = tuple(detect_private(text))
    private = bool(hits)
    long = is_long(text)
    score, reasons = complexity(text)
    complex_query = score >= COMPLEX_MIN_SCORE
    # «Сразу в облако» только без личных данных. Офлайн этот флаг не отменяет:
    # он говорит, что облако было бы нужно, если бы сеть была.
    would_prefer_cloud = (long or complex_query) and not private
    if private:
        plan = "local_only"
        reason = "private"
        cloud_allowed = False
    elif not network_up:
        plan = "local_only_offline"
        reason = "offline"
        cloud_allowed = False
    elif long or complex_query:
        plan = "cloud_direct"
        reason = "long" if long else "complex"
        cloud_allowed = True
    else:
        plan = "local_then_cloud"
        reason = "simple"
        cloud_allowed = True
    return Decision(
        plan=plan,
        reason=reason,
        private=private,
        long=long,
        complex=complex_query,
        network_up=network_up,
        cloud_allowed=cloud_allowed,
        would_prefer_cloud=would_prefer_cloud,
        complexity_score=score,
        complexity_reasons=tuple(reasons),
        private_hits=hits,
    )


def banner(*, network_up: bool, key_loaded: bool) -> str:
    if not network_up:
        return MODE_OFFLINE
    if not key_loaded:
        return MODE_NO_KEY
    return MODE_ONLINE
