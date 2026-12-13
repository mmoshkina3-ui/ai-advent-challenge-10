"""Загрузка дня 29 и через него дня 28. Файлы этих дней не меняются.

На время импорта одноимённые модули убираются из sys.modules, затем возвращаются.
Объекты дня 29 остаются в кэше.
"""

from __future__ import annotations

import importlib.util
import sys
from typing import Any

import paths

_CACHE: dict[str, Any] | None = None

# Имена, которыми день 29, день 28 и этот каталог перекрывают друг друга.
_SHADOW = (
    "paths",
    "settings",
    "bridge",
    "prompts",
    "runner",
    "report",
    "metrics",
    "choice",
    "chat",
    "check_opt",
    "agent",
    "schema",
    "score",
    "ollama",
    "context",
    "cloud",
    "eval",
    "questions",
    "cite",
    "parse",
    "refuse",
    "support",
    "search",
)


class _CachedMetricsLoader:
    """Отдаёт уже загруженный metrics дня 29 и не выполняет файл заново."""

    def create_module(self, spec):
        module = (_CACHE or {}).get("metrics")
        if module is None:
            raise ImportError("metrics дня 29 ещё не загружены")
        return module

    def exec_module(self, module) -> None:
        return None


class _Day29MetricsFinder:
    """Находит metrics дня 29, когда его уже нет ни в sys.modules, ни в sys.path."""

    def find_spec(self, fullname, path, target=None):
        if fullname != "metrics":
            return None
        if (_CACHE or {}).get("metrics") is None:
            return None
        return importlib.util.spec_from_loader(fullname, _CachedMetricsLoader())


_FINDER = _Day29MetricsFinder()


def _keep_day29_metrics_importable() -> None:
    """chat.py дня 29 делает `from metrics import ...` уже после возврата моста.

    На время загрузки day29 убирается из sys.path, а sys.modules возвращается
    как было. Без повторной публикации metrics живой прогон падает с
    ModuleNotFoundError и не сохраняет ответы.
    """
    module = (_CACHE or {}).get("metrics")
    if module is None:
        return
    sys.modules["metrics"] = module
    if _FINDER not in sys.meta_path:
        sys.meta_path.insert(0, _FINDER)


def load_day29() -> dict[str, Any]:
    """Модули дня 29 и оценка дня 28. Сеть здесь не открывается."""
    global _CACHE
    if _CACHE is not None:
        _keep_day29_metrics_importable()
        return _CACHE
    front = [str(paths.DAY29)]
    saved = {name: sys.modules[name] for name in _SHADOW if name in sys.modules}
    saved_path = list(sys.path)
    try:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        sys.path = front + [item for item in saved_path if item not in front]
        import bridge as day29_bridge
        import chat as day29_chat
        import metrics as day29_metrics
        import runner as day29_runner
        import settings as day29_settings

        day28 = day29_bridge.load_day28()
        _CACHE = {
            "bridge": day29_bridge,
            "chat": day29_chat,
            "metrics": day29_metrics,
            "runner": day29_runner,
            "settings29": day29_settings,
            "day28": day28,
            "score": day28["score"],
            "schema": day28["schema"],
            "prompts28": day28["prompts"],
            "context": day28["context"],
            "ollama": day28["ollama"],
            "agent": day28["agent"],
        }
    finally:
        for name in _SHADOW:
            sys.modules.pop(name, None)
        sys.modules.update(saved)
        sys.path[:] = saved_path
    _keep_day29_metrics_importable()
    return _CACHE


def core() -> dict[str, Any]:
    """Вопросы, оценка, цитаты и отказы дня 24 через мост дня 28."""
    return load_day29()["day28"]["bridge"].load_core()
