"""Один активный ответ.

Новый запрос отменяет текущую генерацию и сразу занимает её место.
Очереди нет: пользователь не ждёт, пока допечатается старый текст.
"""

from __future__ import annotations

import threading
from collections.abc import Callable


def _call(closer: Callable[[], None]) -> None:
    try:
        closer()
    except Exception:
        return


class Generation:
    def __init__(self, gen_id: str):
        self.id = gen_id
        self.cancel_event = threading.Event()
        self.reason = ""
        self._lock = threading.Lock()
        self._closers: list[Callable[[], None]] = []

    def bind_close(self, closer: Callable[[], None]) -> None:
        with self._lock:
            self._closers.append(closer)
            already = self.cancel_event.is_set()
        if already:
            _call(closer)

    def cancel(self, reason: str) -> None:
        with self._lock:
            already = self.cancel_event.is_set()
            if not self.reason:
                self.reason = reason or "user"
            self.cancel_event.set()
            closers = () if already else tuple(self._closers)
        for closer in closers:
            _call(closer)


class ChatSession:
    POLICY = "cancel_and_replace"

    def __init__(self):
        self._lock = threading.Lock()
        self.active: Generation | None = None
        self._seq = 0

    def begin(self) -> Generation:
        with self._lock:
            self._seq += 1
            gen = Generation(f"g{self._seq}")
            previous = self.active
            self.active = gen
        if previous is not None:
            previous.cancel("replaced")
        return gen

    def finish(self, gen: Generation) -> None:
        with self._lock:
            if self.active is gen:
                self.active = None

    def cancel_active(self, reason: str = "user") -> Generation | None:
        with self._lock:
            gen = self.active
        if gen is None:
            return None
        gen.cancel(reason)
        return gen

    def current(self) -> Generation | None:
        with self._lock:
            return self.active
