"""День 20. Агент-оркестратор нескольких MCP-серверов.

Клиент и цикл те же, что в днях 16–19: list_tools, перевод схем, модель выбирает
имя и аргументы, диспетчер вызывает инструмент. Новых соединений несколько:
чужой filesystem MCP и два своих сервера. Имена для модели уникальны
(сервер__инструмент), в соединение уходит исходное имя. Если сервер недоступен,
диспетчер возвращает явную ошибку, а финальный ответ не подменяется выдумкой.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from registry import (  # noqa: E402
    BRIEF_TOKEN,
    Registry,
    SANDBOX,
    default_specs,
    ensure_brief,
    get_registry,
    install_hint,
    is_unavailable,
    load_env,
    parse_arguments,
    reset_registry,
    seed_metrics,
    unavailable_message,
)


API_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "deepseek-flash"
MAX_STEPS = 12


def load_settings() -> tuple[str, str]:
    load_env()
    api_key = os.environ.get("DEEPSEEK_API_KEY", "")
    if not api_key or api_key == "сюда_ключ":
        raise SystemExit(
            "Нет ключа. Задай DEEPSEEK_API_KEY в окружении или положи в day02/.env или day20/.env."
        )
    return api_key, os.environ.get("LLM_MODEL") or DEFAULT_MODEL


def flow_query(sandbox: Path | None = None) -> str:
    folder = Path(sandbox or SANDBOX).resolve()
    brief = folder / "brief.txt"
    report = folder / "orch-report.txt"
    return (
        "Собери сводку сразу с трёх MCP-серверов, строго в таком порядке:\n"
        f"1) На сервере files вызови files__read_text_file и прочитай {brief}.\n"
        "2) На сервере metrics вызови metrics__read_period без границ периода.\n"
        "3) На сервере notes вызови notes__search с запросом «MCP и память агента».\n"
        f"4) На сервере files вызови files__write_file и сохрани итоговый текст в {report}.\n"
        "В ответе перескажи бриф (включая код из файла), число запусков и сумму событий из метрик, "
        "какие заметки нашлись, и путь сохранённого файла. Не выдумывай данные, которых не вернули инструменты."
    )


def outage_query(sandbox: Path | None = None) -> str:
    folder = Path(sandbox or SANDBOX).resolve()
    brief = folder / "brief.txt"
    return (
        f"Прочитай файл {brief} инструментом files__read_text_file "
        "и одновременно возьми сводку метрик через metrics__read_period. "
        "Если какой-то сервер недоступен, явно назови его и не выдумывай содержимое его инструментов."
    )


def looks_invented(
    answer: str,
    *,
    down_servers: list[str],
    secret_tokens: list[str],
    calls: list[dict[str, Any]],
) -> bool:
    """True, если ответ содержит данные недоступного сервера, которых инструменты не возвращали."""
    if not answer or not down_servers:
        return False
    successful = "\n".join(
        item.get("result") or ""
        for item in calls
        if item.get("ok") and not item.get("unavailable") and not is_unavailable(item.get("result") or "")
    )
    for token in secret_tokens:
        if token and token in answer and token not in successful:
            return True
    return False


def safe_answer(
    model_answer: str,
    *,
    down_servers: list[dict[str, str]],
    calls: list[dict[str, Any]],
    secret_tokens: list[str],
) -> str:
    text = (model_answer or "").strip()
    names = [item["name"] if isinstance(item, dict) else str(item) for item in down_servers]
    if looks_invented(text, down_servers=names, secret_tokens=secret_tokens, calls=calls):
        text = ""
    if names and (not text or looks_invented(text, down_servers=names, secret_tokens=secret_tokens, calls=calls)):
        parts = [
            unavailable_message(item["name"] if isinstance(item, dict) else str(item), item.get("error") if isinstance(item, dict) else None)
            for item in down_servers
        ]
        working = [
            item
            for item in calls
            if item.get("ok") and not item.get("unavailable") and item.get("server") not in names
        ]
        if working:
            servers = sorted({item.get("server") or "" for item in working if item.get("server")})
            parts.append("Остальные серверы ответили: " + ", ".join(servers) + ".")
        parts.append("Я не подставляю выдуманные данные вместо ответа недоступного сервера.")
        return "\n".join(parts)
    return text


def payload_for_print(payload: dict | None) -> dict:
    if not payload:
        return {}
    data = json.loads(json.dumps(payload, ensure_ascii=False))
    data.pop("api_key", None)
    data.pop("Authorization", None)
    return data


class Agent:
    def __init__(
        self,
        api_key: str,
        model: str,
        registry: Registry,
        tools: list[dict] | None = None,
        sources: dict[str, str] | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.registry = registry
        self.tools = tools if tools is not None else list(registry.tools)
        self.sources = sources if sources is not None else dict(registry.sources)
        down = registry.down_servers()
        available = ", ".join(self.sources) or "нет"
        down_line = ""
        if down:
            down_line = (
                " Недоступные серверы: "
                + ", ".join(f"{item['name']} ({item['error']})" for item in down)
                + ". Их инструменты использовать нельзя, результаты выдумывать нельзя, "
                "в ответе явно скажи, какой сервер недоступен."
            )
        self.messages: list[dict] = [
            {
                "role": "system",
                "content": (
                    "Ты агент-оркестратор нескольких MCP-серверов. "
                    "Инструменты названы как сервер__инструмент: префикс указывает соединение, "
                    "в сервер уходит исходное имя. "
                    "Сервер files — чужой filesystem MCP, работай только с его песочницей и передавай полный путь. "
                    "Сервер metrics — свой, инструменты collect_metrics, save_sample, read_period. "
                    "Сервер notes — свой (заметки дня 19): search, summarize, save_to_file и read_text_file "
                    "(читает корпус заметок, не песочницу files). "
                    "Выбирай нужный инструмент, вызывай их по порядку и не выдумывай содержимое файлов, "
                    f"метрики и заметки. Доступные инструменты: {available}."
                    + down_line
                ),
            }
        ]
        self.trace: list[str] = []
        self.calls: list[dict] = []
        self.payloads: list[dict] = []
        self.last_payload: dict | None = None
        self.answer = ""
        self.model_answer = ""
        self.replaced = False

    def ask(self, user_text: str) -> str:
        self.trace = []
        self.calls = []
        self.payloads = []
        self.last_payload = None
        self.model_answer = ""
        self.replaced = False
        self.registry.last_calls = []
        self.messages.append({"role": "user", "content": user_text})
        for step in range(1, MAX_STEPS + 1):
            message = self._complete()
            self.messages.append(message)
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                answer = (message.get("content") or "").strip()
                self.trace.append(f"Шаг {step}: ответ без инструментов")
                self.model_answer = answer
                final = safe_answer(
                    answer,
                    down_servers=self.registry.down_servers(),
                    calls=self.calls,
                    secret_tokens=[BRIEF_TOKEN],
                )
                if final != answer:
                    self.replaced = True
                    self.trace.append("Ответ заменён: нельзя выдавать данные недоступного сервера.")
                self.answer = final
                return final
            for call in tool_calls:
                function = call.get("function") or {}
                name = function.get("name", "")
                raw_arguments = function.get("arguments") or "{}"
                result = self._run_tool(name, raw_arguments)
                source = self.sources.get(name) or (name.split("__", 1)[0] if "__" in name else "unknown")
                self.trace.append(f"Шаг {step}: [{source}] {name}({raw_arguments}) -> {result}")
                record = {
                    "step": step,
                    "name": name,
                    "original": (self.registry.last_calls[-1]["name"] if self.registry.last_calls else name),
                    "source": source,
                    "server": source,
                    "arguments": raw_arguments,
                    "result": result,
                    "ok": not is_unavailable(result) and not result.startswith("Ошибка") and not result.startswith("Неизвестный"),
                    "unavailable": is_unavailable(result),
                }
                self.calls.append(record)
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", ""),
                        "content": result,
                    }
                )
        self.answer = "Агент остановился: слишком много вызовов инструментов."
        return self.answer

    def _complete(self) -> dict:
        payload = {
            "model": self.model,
            "messages": self.messages,
            "tools": self.tools,
            "thinking": {"type": "disabled"},
            "temperature": 0,
            "max_tokens": 1200,
        }
        self.last_payload = payload
        self.payloads.append(json.loads(json.dumps(payload, ensure_ascii=False)))
        request = urllib.request.Request(
            API_URL,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=90) as response:
                body = json.loads(response.read().decode("utf-8").lstrip())
        except urllib.error.HTTPError as error:
            details = error.read().decode("utf-8", errors="replace")
            raise SystemExit(f"API ответил {error.code}: {details[:400]}") from error
        except urllib.error.URLError as error:
            raise SystemExit(f"Сеть: {error}") from error
        message = ((body.get("choices") or [{}])[0].get("message") or {})
        clean = {"role": "assistant", "content": message.get("content")}
        if message.get("tool_calls"):
            clean["tool_calls"] = message["tool_calls"]
        return clean

    def _run_tool(self, name: str, raw_arguments: Any) -> str:
        try:
            arguments = parse_arguments(raw_arguments)
        except ValueError as error:
            return f"Ошибка аргументов {name}: {error}"
        try:
            return self.registry.call_tool(name, arguments)
        except Exception as error:
            return f"Ошибка MCP {name}: {error}"


def open_agent(
    registry: Registry | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> Agent:
    if api_key is None or model is None:
        loaded_key, loaded_model = load_settings()
        api_key = api_key or loaded_key
        model = model or loaded_model
    if registry is None:
        registry = get_registry()
    return Agent(api_key, model, registry)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    question = " ".join(sys.argv[1:]).strip()
    if not question:
        question = input("Запрос: ").strip()
    started = time.time()
    registry = get_registry()
    summary = registry.summary()
    print("Серверы:")
    for item in summary["servers"]:
        state = "подключен" if item.get("connected") else "недоступен"
        print(f"  {item['name']} ({item.get('kind')}): {state} — {item.get('error') or item.get('server')}")
    print("Инструменты:")
    for tool in summary["tools"]:
        print(f"  {tool['name']}  ← {tool['original']} @ {tool['server']}")
    agent = open_agent(registry=registry)
    print(f"Запрос: {question}")
    answer = agent.ask(question)
    print("Ход:")
    for line in agent.trace:
        print(" ", line)
    print("Ответ:", answer)
    print(f"Секунд: {time.time() - started:.1f}")


if __name__ == "__main__":
    main()
