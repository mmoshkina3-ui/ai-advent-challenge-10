"""Реестр нескольких MCP-соединений дня 20.

Поднимает три сервера (чужой filesystem и два своих), собирает инструменты
в один список с уникальными именами, маршрутизирует вызов в нужное соединение
исходным именем и гарантированно закрывает все соединения.
"""

from __future__ import annotations

import atexit
import asyncio
import json
import os
import shutil
import sys
import threading
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
DAY18 = REPO / "day18"
DAY19 = REPO / "day19"
SANDBOX = ROOT / "sandbox"
DEFAULT_DB = ROOT / "metrics.db"
DEFAULT_OUT = ROOT / "out"

SERVER_FILES = "files"
SERVER_METRICS = "metrics"
SERVER_NOTES = "notes"
MCP_PACKAGE = "@modelcontextprotocol/server-filesystem"
MISSING_COMMAND = "__missing_mcp_server_day20__"
UNAVAILABLE_MARK = "Сервер недоступен:"
BRIEF_TOKEN = "ORCH-20-BRIEF"


class McpError(RuntimeError):
    """MCP-сервер не запустился или вызов инструмента не удался."""


def load_env() -> None:
    for path in (ROOT / ".env", REPO / "day02" / ".env"):
        if not path.exists():
            continue
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip('"').strip("'"))


def ensure_mcp() -> None:
    try:
        import mcp  # noqa: F401
    except ImportError as error:
        raise McpError(f"Пакет mcp не установлен ({error}).\n{install_hint()}") from error


def install_hint() -> str:
    return (
        "Чтобы запустить оркестрацию дня 20, нужны:\n"
        "1) пакет Python: pip install -U \"mcp>=2\" (см. day20/requirements.txt);\n"
        "2) Node.js с командой npx для чужого сервера "
        f"{MCP_PACKAGE}. На Windows поставь LTS с https://nodejs.org/ и проверь, "
        "что `npx -v` работает в том же терминале.\n"
        "Свои серверы стартуют тем же интерпретатором, что и агент (sys.executable): "
        "метрики — day18/server.py, заметки — day20/notes_server.py (обёртка над днём 19).\n"
        f"Первый запуск скачает пакет: npx -y {MCP_PACKAGE} <папка-песочницы>."
    )


def npx_command() -> str:
    """На Windows npx — это npx.cmd, иначе subprocess его не находит."""
    if os.name == "nt":
        try:
            from mcp.os.win32.utilities import get_windows_executable_command

            return get_windows_executable_command("npx")
        except Exception:
            return shutil.which("npx.cmd") or shutil.which("npx") or "npx.cmd"
    return shutil.which("npx") or "npx"


def unique_name(server: str, tool: str) -> str:
    return f"{server}__{tool}"


def split_name(exposed: str) -> tuple[str, str]:
    if "__" not in (exposed or ""):
        raise ValueError(f"ожидалось имя вида сервер__инструмент, получено: {exposed}")
    server, original = exposed.split("__", 1)
    if not server or not original:
        raise ValueError(f"ожидалось имя вида сервер__инструмент, получено: {exposed}")
    return server, original


def mcp_to_openai(tool: Any, exposed: str | None = None, server: str | None = None) -> dict:
    params = dict(getattr(tool, "input_schema", None) or {"type": "object", "properties": {}})
    params.pop("$schema", None)
    if "type" not in params:
        params["type"] = "object"
    name = exposed or tool.name
    description = (tool.description or tool.name).strip()
    if server:
        description = f"[сервер {server}] {description}"
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": params,
        },
    }


def format_mcp_result(result: Any) -> str:
    if getattr(result, "is_error", False):
        prefix = "Ошибка MCP: "
    else:
        prefix = ""
    parts: list[str] = []
    for block in getattr(result, "content", None) or []:
        text = getattr(block, "text", None)
        if text:
            parts.append(text)
        else:
            parts.append(str(block))
    if not parts and getattr(result, "structured_content", None):
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return prefix + ("\n".join(parts) if parts else str(result))


def parse_arguments(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("аргументы инструмента не являются JSON")
        if isinstance(data, dict):
            return data
    raise ValueError("аргументы инструмента должны быть объектом")


def unavailable_message(server: str, error: str | None = None) -> str:
    reason = (error or "соединение не установлено").strip()
    return f"{UNAVAILABLE_MARK} «{server}». {reason} Результат этого сервера получить нельзя, выдумывать его нельзя."


def is_unavailable(text: str) -> bool:
    return (text or "").startswith(UNAVAILABLE_MARK)


@dataclass
class ServerSpec:
    name: str
    kind: str
    title: str
    command: str
    args: list[str]
    cwd: str | None = None
    env: dict[str, str] | None = None
    timeout: float = 60


@dataclass
class Route:
    exposed: str
    server: str
    original: str


def default_paths(metrics_db: Path | None = None, out_dir: Path | None = None, sandbox: Path | None = None) -> dict[str, Path]:
    return {
        "sandbox": Path(sandbox or os.environ.get("ORCH_SANDBOX") or SANDBOX).resolve(),
        "metrics_db": Path(metrics_db or os.environ.get("METRICS_DB") or DEFAULT_DB).resolve(),
        "out_dir": Path(out_dir or os.environ.get("PIPELINE_OUT") or DEFAULT_OUT).resolve(),
    }


def default_specs(
    metrics_db: Path | None = None,
    out_dir: Path | None = None,
    sandbox: Path | None = None,
) -> list[ServerSpec]:
    paths = default_paths(metrics_db=metrics_db, out_dir=out_dir, sandbox=sandbox)
    sandbox_path = paths["sandbox"]
    sandbox_path.mkdir(parents=True, exist_ok=True)
    paths["out_dir"].mkdir(parents=True, exist_ok=True)
    paths["metrics_db"].parent.mkdir(parents=True, exist_ok=True)

    def env_with(**extra: str) -> dict[str, str]:
        env = dict(os.environ)
        env.update(extra)
        return env

    pythonpath_notes = str(DAY19) + os.pathsep + env_with().get("PYTHONPATH", "")
    pythonpath_metrics = str(DAY18) + os.pathsep + env_with().get("PYTHONPATH", "")
    return [
        ServerSpec(
            name=SERVER_FILES,
            kind="foreign",
            title="Чужой filesystem MCP",
            command=npx_command(),
            args=["-y", MCP_PACKAGE, str(sandbox_path)],
            cwd=str(sandbox_path),
            env=env_with(),
            timeout=120,
        ),
        ServerSpec(
            name=SERVER_METRICS,
            kind="own",
            title="Свой сервер метрик (день 18)",
            command=sys.executable,
            args=[str(DAY18 / "server.py")],
            cwd=str(DAY18),
            env=env_with(METRICS_DB=str(paths["metrics_db"]), PYTHONPATH=pythonpath_metrics),
            timeout=60,
        ),
        ServerSpec(
            name=SERVER_NOTES,
            kind="own",
            title="Свой сервер заметок (обёртка дня 19)",
            command=sys.executable,
            args=[str(ROOT / "notes_server.py")],
            cwd=str(ROOT),
            env=env_with(PIPELINE_OUT=str(paths["out_dir"]), PYTHONPATH=pythonpath_notes),
            timeout=60,
        ),
    ]


def down_spec(spec: ServerSpec, reason: str | None = None) -> ServerSpec:
    return ServerSpec(
        name=spec.name,
        kind=spec.kind,
        title=spec.title,
        command=MISSING_COMMAND,
        args=["--down", spec.name],
        cwd=spec.cwd,
        env=spec.env,
        timeout=5,
    )


class Connection:
    """Одно stdio-соединение с MCP-сервером."""

    def __init__(self, spec: ServerSpec) -> None:
        self.spec = spec
        self.name = spec.name
        self.kind = spec.kind
        self.title = spec.title
        self.command = spec.command
        self.args = list(spec.args)
        self.cwd = spec.cwd
        self.env = spec.env
        self.timeout = spec.timeout
        self.tools: list[Any] = []
        self.server_name = ""
        self.error: str | None = None
        self.connected = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stack: AsyncExitStack | None = None
        self._client: Any = None
        self._lock = threading.Lock()
        self._calls: list[dict[str, Any]] = []

    def mark_unavailable(self, error: str) -> None:
        self.close()
        self.connected = False
        self.error = error
        self.tools = []

    def start(self, timeout: float | None = None, raise_on_fail: bool = True) -> "Connection":
        with self._lock:
            if self._client is not None:
                return self
            try:
                ensure_mcp()
                if not self.command or self.command == MISSING_COMMAND:
                    raise McpError(f"команда сервера «{self.name}» недоступна: {self.command or 'пусто'}")
                if not shutil.which(self.command) and not Path(self.command).exists():
                    raise McpError(f"не найден исполняемый файл сервера «{self.name}»: {self.command}")
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._run_loop,
                    daemon=True,
                    name=f"mcp-stdio-day20-{self.name}",
                )
                self._thread.start()
                future = asyncio.run_coroutine_threadsafe(self._connect(), self._loop)
                future.result(timeout=timeout or self.timeout)
            except Exception as error:
                self.close()
                text = str(error) or error.__class__.__name__
                self.connected = False
                self.error = text
                if raise_on_fail:
                    raise McpError(
                        f"Не удалось установить MCP-соединение «{self.name}»: {text}\n{install_hint()}"
                    ) from error
                return self
            self.connected = True
            self.error = None
            return self

    def list_tools(self) -> list[Any]:
        if self._client is None:
            raise McpError(f"MCP-соединение «{self.name}» не установлено")
        result = self._submit(self._client.list_tools(), timeout=30)
        self.tools = list(result.tools)
        return self.tools

    def call_tool(self, name: str, arguments: dict) -> str:
        if self._client is None or not self.connected:
            text = unavailable_message(self.name, self.error)
            self._calls.append({"name": name, "arguments": arguments, "result": text, "ok": False})
            return text
        result = self._submit(self._client.call_tool(name, arguments), timeout=60)
        text = format_mcp_result(result)
        self._calls.append({"name": name, "arguments": arguments, "result": text, "ok": not getattr(result, "is_error", False)})
        return text

    def close(self) -> None:
        loop, stack, thread = self._loop, self._stack, self._thread
        self._client = None
        self._stack = None
        self.connected = False
        if loop and stack is not None:
            try:
                asyncio.run_coroutine_threadsafe(stack.aclose(), loop).result(timeout=8)
            except Exception:
                pass
        if loop and loop.is_running():
            loop.call_soon_threadsafe(loop.stop)
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=5)
        self._loop = None
        self._thread = None

    def summary(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "kind": self.kind,
            "connected": self.connected,
            "server": self.server_name or self.name,
            "command": self.command,
            "args": self.args,
            "error": self.error,
            "tools": [
                {
                    "name": tool.name,
                    "exposed": unique_name(self.name, tool.name),
                    "description": (tool.description or "").split("\n", 1)[0],
                }
                for tool in self.tools
            ],
        }

    def _run_loop(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()
        self._loop.close()

    async def _connect(self) -> None:
        from mcp import Client, StdioServerParameters

        params = StdioServerParameters(
            command=self.command,
            args=self.args,
            cwd=self.cwd,
            env=self.env,
        )
        stack = AsyncExitStack()
        client = await stack.enter_async_context(Client(params))
        listed = await client.list_tools()
        info = getattr(client, "server_info", None)
        self.server_name = getattr(info, "name", "") or self.name
        self._stack = stack
        self._client = client
        self.tools = list(listed.tools)
        self.error = None
        self.connected = True

    def _submit(self, coro: Any, timeout: float) -> Any:
        if self._loop is None:
            raise McpError(f"MCP-соединение «{self.name}» не установлено")
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=timeout)


class Registry:
    """Сводный список инструментов, маршрут по имени и жизненный цикл соединений."""

    def __init__(self, specs: list[ServerSpec] | None = None) -> None:
        self.specs = specs or default_specs()
        self.connections: dict[str, Connection] = {}
        self.routes: dict[str, Route] = {}
        self.tools: list[dict] = []
        self.sources: dict[str, str] = {}
        self.last_calls: list[dict[str, Any]] = field(default_factory=list)  # type: ignore[assignment]
        self.last_calls = []
        self._started = False
        self._atexit = False
        self._lock = threading.Lock()

    def start_all(self, down: list[str] | None = None) -> "Registry":
        with self._lock:
            self.close_all()
            failed: list[str] = []
            try:
                for spec in self.specs:
                    if down and spec.name in down:
                        conn = Connection(down_spec(spec))
                        try:
                            conn.start(timeout=5, raise_on_fail=False)
                        except Exception as error:
                            conn.mark_unavailable(str(error))
                        if conn.connected:
                            conn.mark_unavailable("сервер должен быть недоступен, но соединение установилось")
                        else:
                            conn.error = conn.error or f"сервер «{spec.name}» намеренно недоступен (нет исполняемого файла {MISSING_COMMAND})"
                        self.connections[spec.name] = conn
                        failed.append(spec.name)
                        continue
                    conn = Connection(spec)
                    conn.start(timeout=spec.timeout, raise_on_fail=False)
                    self.connections[spec.name] = conn
                    if not conn.connected:
                        failed.append(spec.name)
                self._rebuild_catalog()
                self._started = True
                if not self._atexit:
                    atexit.register(self.close_all)
                    self._atexit = True
            except Exception:
                self.close_all()
                raise
            return self

    def _rebuild_catalog(self) -> None:
        self.routes = {}
        self.tools = []
        self.sources = {}
        for spec in self.specs:
            conn = self.connections.get(spec.name)
            if conn is None or not conn.connected:
                continue
            for tool in conn.tools:
                exposed = unique_name(conn.name, tool.name)
                self.routes[exposed] = Route(exposed=exposed, server=conn.name, original=tool.name)
                self.tools.append(mcp_to_openai(tool, exposed=exposed, server=conn.name))
                self.sources[exposed] = conn.name

    def call_tool(self, name: str, arguments: dict | None = None) -> str:
        arguments = arguments or {}
        server = ""
        original = name
        route = self.routes.get(name)
        if route is not None:
            server, original = route.server, route.original
        elif "__" in name:
            try:
                server, original = split_name(name)
            except ValueError:
                server = ""
        elif name in self.connections:
            server, original = name, name
        else:
            # имя без префикса: если оно уникально среди живых маршрутов — пустим туда,
            # если нет — откажем, чтобы не выбрать «не тот» сервер при коллизии.
            matches = [item for item in self.routes.values() if item.original == name]
            if len(matches) == 1:
                server, original = matches[0].server, matches[0].original
                name = matches[0].exposed
            elif len(matches) > 1:
                text = (
                    f"Имя инструмента «{name}» есть на нескольких серверах: "
                    + ", ".join(item.exposed for item in matches)
                    + ". Вызови уникальное имя."
                )
                self.last_calls.append(
                    {"exposed": name, "server": "", "name": name, "arguments": arguments, "result": text, "ok": False}
                )
                return text
        if not server:
            text = f"Неизвестный инструмент: {name}"
            self.last_calls.append(
                {"exposed": name, "server": "", "name": original, "arguments": arguments, "result": text, "ok": False}
            )
            return text
        conn = self.connections.get(server)
        if conn is None or not conn.connected:
            text = unavailable_message(server, None if conn is None else conn.error)
            self.last_calls.append(
                {
                    "exposed": name,
                    "server": server,
                    "name": original,
                    "arguments": arguments,
                    "result": text,
                    "ok": False,
                    "unavailable": True,
                }
            )
            return text
        text = conn.call_tool(original, arguments)
        self.last_calls.append(
            {
                "exposed": name,
                "server": server,
                "name": original,
                "arguments": arguments,
                "result": text,
                "ok": not is_unavailable(text) and not text.startswith("Ошибка MCP:"),
                "unavailable": is_unavailable(text),
            }
        )
        return text

    def close_all(self) -> None:
        for conn in list(self.connections.values()):
            try:
                conn.close()
            except Exception:
                pass
        self._started = False

    def connected_servers(self) -> list[str]:
        return [name for name, conn in self.connections.items() if conn.connected]

    def down_servers(self) -> list[dict[str, str]]:
        items = []
        for spec in self.specs:
            conn = self.connections.get(spec.name)
            if conn is None or not conn.connected:
                items.append(
                    {
                        "name": spec.name,
                        "title": spec.title,
                        "error": (conn.error if conn else "соединение не создано") or "недоступен",
                    }
                )
        return items

    def schemas(self) -> list[dict]:
        return list(self.tools)

    def summary(self) -> dict[str, Any]:
        return {
            "connected": bool(self.connected_servers()),
            "servers": [self.connections[spec.name].summary() if spec.name in self.connections else {
                "name": spec.name,
                "title": spec.title,
                "kind": spec.kind,
                "connected": False,
                "error": "соединение не создано",
                "tools": [],
            } for spec in self.specs],
            "tools": [
                {
                    "name": route.exposed,
                    "original": route.original,
                    "server": route.server,
                    "source": "mcp",
                    "description": next(
                        (
                            (item.get("function") or {}).get("description")
                            for item in self.tools
                            if (item.get("function") or {}).get("name") == route.exposed
                        ),
                        route.original,
                    ),
                }
                for route in self.routes.values()
            ],
            "tool_count": len(self.routes),
            "down": self.down_servers(),
        }

    def __enter__(self) -> "Registry":
        return self.start_all()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close_all()


def seed_metrics(db: Path) -> dict[str, Any]:
    """Кладёт в базу четыре снимка, как после нескольких запусков планировщика."""
    if str(DAY18) not in sys.path:
        sys.path.insert(0, str(DAY18))
    import source as metric_source
    import store

    os.environ["METRICS_DB"] = str(db)
    if db.exists():
        db.unlink()
    from datetime import datetime, timedelta

    base = datetime.now().astimezone()
    for tick in range(1, 5):
        values = metric_source.values_for_tick(tick)
        store.save_sample(
            {
                "tick": tick,
                "collected_at": (base - timedelta(seconds=4 - tick)).isoformat(timespec="seconds"),
                "events": values["events"],
                "latency_ms": values["latency_ms"],
                "errors": values["errors"],
                "rss_kb": 1000,
                "source": "local-queue",
            },
            path=db,
        )
    return store.read_period(path=db)


def ensure_brief(sandbox: Path | None = None) -> Path:
    folder = Path(sandbox or SANDBOX)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "brief.txt"
    if not path.exists():
        path.write_text(
            "Бриф оркестрации MCP\n\n"
            "Собери одну сводку из трёх серверов: прочитай этот бриф на сервере files, "
            "возьми накопленные метрики очереди на сервере metrics и найди заметки про MCP "
            "и память агента на сервере notes. Потом сохрани итоговый текст обратно в "
            "песочницу файлом orch-report.txt.\n\n"
            f"Код брифа: {BRIEF_TOKEN}\n",
            encoding="utf-8",
        )
    return path


_REGISTRY: Registry | None = None
_REGISTRY_LOCK = threading.Lock()


def get_registry(start: bool = True, down: list[str] | None = None) -> Registry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = Registry()
        if start and not _REGISTRY._started:
            _REGISTRY.start_all(down=down)
        return _REGISTRY


def reset_registry(
    specs: list[ServerSpec] | None = None,
    down: list[str] | None = None,
) -> Registry:
    global _REGISTRY
    with _REGISTRY_LOCK:
        if _REGISTRY is not None:
            _REGISTRY.close_all()
            _REGISTRY = None
        _REGISTRY = Registry(specs=specs)
        _REGISTRY.start_all(down=down)
        return _REGISTRY
