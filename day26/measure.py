"""Разбор замеров локальной модели. Сеть и веса здесь не нужны."""

from __future__ import annotations

import hashlib
import os
import re
import threading
from pathlib import Path

_GO_UNIT = re.compile(r"(\d+(?:\.\d+)?)(ms|us|µs|ns|s|m|h)")
_GO_SCALE = {
    "h": 3600.0,
    "m": 60.0,
    "s": 1.0,
    "ms": 1e-3,
    "us": 1e-6,
    "µs": 1e-6,
    "ns": 1e-9,
}

_VERBOSE_LABELS = {
    "total duration": "total_seconds",
    "load duration": "load_seconds",
    "prompt eval duration": "prompt_eval_seconds",
    "prompt eval rate": "prompt_tokens_per_second",
    "eval duration": "eval_seconds",
    "eval rate": "eval_tokens_per_second",
    "prompt eval count": "prompt_eval_count",
    "eval count": "eval_count",
}

SLOW_WALL_SECONDS = 120.0

_MEMORY_NEEDLES = (
    "out of memory",
    "oom",
    "cannot allocate",
    "more system memory",
    "not enough memory",
    "insufficient memory",
    "cuda out of memory",
    "signal: killed",
    "killed",
    "model failed to load",
)


def tokens_per_second(count: int | None, duration_ns: int | None) -> float | None:
    if count is None or duration_ns is None:
        return None
    if count <= 0 or duration_ns <= 0:
        return None
    return count / (duration_ns / 1_000_000_000)


def parse_generate_response(body: dict) -> dict:
    """Поля таймингов из JSON /api/generate. Пустые значения не превращаем в ноль скорости."""
    eval_count = _optional_int(body.get("eval_count"))
    eval_duration = _optional_int(body.get("eval_duration"))
    prompt_count = _optional_int(body.get("prompt_eval_count"))
    prompt_duration = _optional_int(body.get("prompt_eval_duration"))
    load_duration = _optional_int(body.get("load_duration"))
    total_duration = _optional_int(body.get("total_duration"))
    error = body.get("error") or ""
    if not isinstance(error, str):
        error = str(error)
    return {
        "answer": body.get("response") if isinstance(body.get("response"), str) else "",
        "model": body.get("model") if isinstance(body.get("model"), str) else "",
        "done": bool(body.get("done")),
        "done_reason": body.get("done_reason") if isinstance(body.get("done_reason"), str) else "",
        "eval_count": eval_count,
        "eval_duration_ns": eval_duration,
        "prompt_eval_count": prompt_count,
        "prompt_eval_duration_ns": prompt_duration,
        "load_duration_ns": load_duration,
        "total_duration_ns": total_duration,
        "eval_tokens_per_second": tokens_per_second(eval_count, eval_duration),
        "prompt_tokens_per_second": tokens_per_second(prompt_count, prompt_duration),
        "load_seconds": None if load_duration is None else load_duration / 1_000_000_000,
        "total_seconds": None if total_duration is None else total_duration / 1_000_000_000,
        "error": error,
    }


def parse_go_duration(text: str) -> float | None:
    """Длительность как в выводе `ollama run --verbose`: 800ms, 1.5s, 1m2.5s."""
    raw = (text or "").strip()
    if not raw:
        return None
    position = 0
    total = 0.0
    matched = False
    for match in _GO_UNIT.finditer(raw):
        if match.start() != position:
            return None
        total += float(match.group(1)) * _GO_SCALE[match.group(2)]
        position = match.end()
        matched = True
    if not matched or position != len(raw):
        return None
    return total


def parse_ollama_verbose(text: str) -> dict:
    parsed: dict = {}
    for raw_line in (text or "").splitlines():
        if ":" not in raw_line:
            continue
        label, value = raw_line.split(":", 1)
        key = _VERBOSE_LABELS.get(label.strip().lower())
        if key is None:
            continue
        value = value.strip()
        if key.endswith("_count"):
            number = re.search(r"\d+", value)
            parsed[key] = int(number.group(0)) if number else None
        elif key.endswith("_tokens_per_second"):
            number = re.search(r"\d+(?:\.\d+)?", value)
            parsed[key] = float(number.group(0)) if number else None
        else:
            token = value.split()[0] if value else ""
            parsed[key] = parse_go_duration(token)
    return parsed


def parse_proc_status(text: str) -> dict:
    """VmRSS и VmHWM из /proc/<pid>/status. В файле они в килобайтах."""
    rss_kib = _status_kib(text, "VmRSS")
    hwm_kib = _status_kib(text, "VmHWM")
    return {
        "vm_rss_bytes": None if rss_kib is None else rss_kib * 1024,
        "vm_hwm_bytes": None if hwm_kib is None else hwm_kib * 1024,
    }


def parse_meminfo(text: str) -> dict:
    wanted = {
        "MemTotal": "mem_total_bytes",
        "MemAvailable": "mem_available_bytes",
        "MemFree": "mem_free_bytes",
        "SwapTotal": "swap_total_bytes",
    }
    found = {name: None for name in wanted.values()}
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        key = parts[0].rstrip(":")
        if key not in wanted:
            continue
        try:
            found[wanted[key]] = int(parts[1]) * 1024
        except ValueError:
            found[wanted[key]] = None
    return found


def parse_cpuinfo(text: str) -> dict:
    model = None
    count = 0
    mhz = None
    for line in (text or "").splitlines():
        if line.lower().startswith("processor") and ":" in line:
            count += 1
        elif line.lower().startswith("model name") and model is None and ":" in line:
            model = line.split(":", 1)[1].strip()
        elif line.lower().startswith("cpu mhz") and mhz is None and ":" in line:
            try:
                mhz = float(line.split(":", 1)[1].strip())
            except ValueError:
                mhz = None
    return {"model": model, "count": count, "mhz": mhz}


def parse_os_release(text: str) -> dict:
    values: dict[str, str] = {}
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key] = value.strip().strip('"').strip("'")
    return {
        "pretty_name": values.get("PRETTY_NAME"),
        "version_id": values.get("VERSION_ID"),
    }


def parse_vmstat_balloon(text: str) -> dict | None:
    inflate = None
    deflate = None
    for line in (text or "").splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        if parts[0] == "balloon_inflate":
            inflate = _optional_int(parts[1])
        elif parts[0] == "balloon_deflate":
            deflate = _optional_int(parts[1])
    if inflate is None:
        return None
    pages = inflate - (deflate or 0)
    return {"inflated_pages": pages, "inflated_bytes": pages * 4096}


def process_name_matches(name: str, needles: tuple[str, ...] = ("ollama", "llama")) -> bool:
    """Имя процесса ollama, Ollama App или llama-server."""
    lowered = Path(name or "").name.lower()
    return any(needle in lowered for needle in needles)


def pagefile_swap_bytes(total_phys: int | None, total_pagefile: int | None) -> int:
    """Файл подкачки: общий page file минус физическая память, если page file больше."""
    if not isinstance(total_phys, int) or not isinstance(total_pagefile, int):
        return 0
    if total_pagefile > total_phys:
        return total_pagefile - total_phys
    return 0


def gpu_from_names(names: list[str]) -> dict:
    cleaned: list[str] = []
    for name in names:
        text = str(name or "").strip()
        if text and text not in cleaned:
            cleaned.append(text)
    return {
        "gpu_present": any("nvidia" in name.lower() for name in cleaned),
        "gpu_name": ", ".join(cleaned) if cleaned else None,
    }


def windows_mem_available() -> int | None:
    """Доступная физическая память через GlobalMemoryStatusEx."""
    return _windows_memory_status()["mem_available_bytes"]


def _windows_memory_status() -> dict:
    import ctypes
    from ctypes import wintypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_uint64),
            ("ullAvailPhys", ctypes.c_uint64),
            ("ullTotalPageFile", ctypes.c_uint64),
            ("ullAvailPageFile", ctypes.c_uint64),
            ("ullTotalVirtual", ctypes.c_uint64),
            ("ullAvailVirtual", ctypes.c_uint64),
            ("ullAvailExtendedVirtual", ctypes.c_uint64),
        ]

    empty = {
        "mem_total_bytes": None,
        "mem_available_bytes": None,
        "mem_free_bytes": None,
        "swap_total_bytes": None,
    }
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (AttributeError, OSError):
        return empty
    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return empty
    total = int(status.ullTotalPhys)
    pagefile = int(status.ullTotalPageFile)
    return {
        "mem_total_bytes": total,
        "mem_available_bytes": int(status.ullAvailPhys),
        "mem_free_bytes": int(status.ullAvailPhys),
        "swap_total_bytes": pagefile_swap_bytes(total, pagefile),
    }


def _windows_cpu_name() -> str:
    import winreg

    path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except OSError:
        return ""


def _windows_gpu_names() -> list[str]:
    import winreg

    base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    names: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as key:
            index = 0
            while True:
                try:
                    sub = winreg.EnumKey(key, index)
                except OSError:
                    break
                index += 1
                if not sub.isdigit():
                    continue
                try:
                    with winreg.OpenKey(key, sub) as child:
                        name = str(winreg.QueryValueEx(child, "DriverDesc")[0]).strip()
                except OSError:
                    continue
                if name and name not in names:
                    names.append(name)
    except OSError:
        return names
    return names


def windows_ollama_rss() -> int:
    """Суммарный Working Set процессов ollama, Ollama App и llama-server."""
    import ctypes
    from ctypes import wintypes

    process_query_information = 0x0400
    process_query_limited_information = 0x1000
    process_vm_read = 0x0010

    class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
    except (AttributeError, OSError):
        return 0
    open_process = kernel32.OpenProcess
    open_process.restype = wintypes.HANDLE
    open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    close_handle = kernel32.CloseHandle
    query_name = kernel32.QueryFullProcessImageNameW
    query_name.restype = wintypes.BOOL
    get_memory = psapi.GetProcessMemoryInfo
    get_memory.restype = wintypes.BOOL

    arr = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD(0)
    if not psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(needed)):
        return 0
    count = needed.value // ctypes.sizeof(wintypes.DWORD)
    total = 0
    access_flags = (
        process_query_limited_information,
        process_query_information | process_vm_read,
    )
    for pid in arr[:count]:
        if not pid:
            continue
        handle = None
        for access in access_flags:
            handle = open_process(access, False, pid)
            if handle:
                break
        if not handle:
            continue
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(32768)
            if not query_name(handle, 0, buf, ctypes.byref(size)):
                continue
            if not process_name_matches(buf.value):
                continue
            counters = PROCESS_MEMORY_COUNTERS_EX()
            counters.cb = ctypes.sizeof(counters)
            if get_memory(handle, ctypes.byref(counters), counters.cb):
                total += int(counters.WorkingSetSize)
        finally:
            close_handle(handle)
    return total


def collect_hardware_windows() -> dict:
    import platform

    memory = _windows_memory_status()
    gpus = gpu_from_names(_windows_gpu_names())
    win = platform.win32_ver()
    cpu = _windows_cpu_name() or platform.processor() or None
    if win and win[0]:
        os_name = f"Microsoft Windows {win[0]}".strip()
    else:
        os_name = platform.platform()
    return {
        "cpu_model": cpu or None,
        "cpu_count": os.cpu_count(),
        "cpu_mhz": None,
        "mem_total_bytes": memory["mem_total_bytes"],
        "mem_available_bytes": memory["mem_available_bytes"],
        "mem_free_bytes": memory["mem_free_bytes"],
        "swap_total_bytes": memory["swap_total_bytes"],
        "balloon": None,
        "gpu_present": gpus["gpu_present"],
        "gpu_name": gpus["gpu_name"],
        "os": os_name,
        "os_version": win[1] if win and win[1] else platform.version(),
        "kernel": platform.version(),
    }


def collect_hardware(
    proc: Path | None = None,
    os_release: Path | None = None,
    kernel: str | None = None,
    gpu_present: bool | None = None,
) -> dict:
    proc_root = proc or Path("/proc")
    if proc is None and not (proc_root / "meminfo").is_file():
        return collect_hardware_windows()
    release_path = os_release or Path("/etc/os-release")
    cpu = parse_cpuinfo(_read_text(proc_root / "cpuinfo"))
    memory = parse_meminfo(_read_text(proc_root / "meminfo"))
    system = parse_os_release(_read_text(release_path))
    balloon = parse_vmstat_balloon(_read_text(proc_root / "vmstat"))
    if kernel is None:
        kernel = _read_text(Path("/proc/sys/kernel/osrelease")).strip() or None
    if gpu_present is None:
        gpu_present = Path("/dev/nvidia0").exists() or Path("/proc/driver/nvidia/version").exists()
    return {
        "cpu_model": cpu["model"],
        "cpu_count": cpu["count"] or None,
        "cpu_mhz": cpu["mhz"],
        "mem_total_bytes": memory["mem_total_bytes"],
        "mem_available_bytes": memory["mem_available_bytes"],
        "mem_free_bytes": memory["mem_free_bytes"],
        "swap_total_bytes": memory["swap_total_bytes"],
        "balloon": balloon,
        "gpu_present": bool(gpu_present),
        "gpu_name": None,
        "os": system["pretty_name"],
        "os_version": system["version_id"],
        "kernel": kernel,
    }


def same_model(left: str, right: str) -> bool:
    return _model_key(left) == _model_key(right) and _model_key(left) != ()


def model_disk_size(tags_body: dict, name: str) -> int | None:
    for item in tags_body.get("models") or []:
        if not isinstance(item, dict):
            continue
        if same_model(str(item.get("name") or ""), name):
            return _optional_int(item.get("size"))
    return None


def ps_entry(ps_body: dict, name: str) -> dict | None:
    for item in ps_body.get("models") or []:
        if isinstance(item, dict) and same_model(str(item.get("name") or ""), name):
            return item
    return None


def ps_size_for(ps_body: dict, name: str) -> int | None:
    entry = ps_entry(ps_body, name)
    if entry is None:
        return None
    return _optional_int(entry.get("size"))


def ps_vram_size(ps_body: dict, name: str) -> int | None:
    entry = ps_entry(ps_body, name)
    if entry is None:
        return None
    return _optional_int(entry.get("size_vram"))


def ps_context_length(ps_body: dict, name: str) -> int | None:
    entry = ps_entry(ps_body, name)
    if entry is None:
        return None
    return _optional_int(entry.get("context_length"))


def context_length_from_show(body: dict) -> int | None:
    info = body.get("model_info") or {}
    if not isinstance(info, dict):
        return None
    for key, value in info.items():
        if not isinstance(key, str):
            continue
        if key.endswith(".context_length") or key.endswith(".context_len"):
            return _optional_int(value)
    return None


def show_summary(body: dict) -> dict:
    details = body.get("details") or {}
    if not isinstance(details, dict):
        details = {}
    return {
        "parameter_size": details.get("parameter_size") if isinstance(details.get("parameter_size"), str) else "",
        "quantization": details.get("quantization_level") if isinstance(details.get("quantization_level"), str) else "",
        "family": details.get("family") if isinstance(details.get("family"), str) else "",
        "format": details.get("format") if isinstance(details.get("format"), str) else "",
        "context_length": context_length_from_show(body),
    }


def prompt_record(text: str, limit: int = 500) -> dict:
    raw = text or ""
    record = {
        "chars": len(raw),
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }
    if len(raw) <= limit:
        record["text"] = raw
    else:
        record["head"] = raw[:120]
        record["tail"] = raw[-120:]
    return record


def looks_like_memory_error(text: str) -> bool:
    lowered = (text or "").lower()
    return any(needle in lowered for needle in _MEMORY_NEEDLES)


def context_honor(
    requested: int,
    realized: int | None,
    declared: int | None,
    load_seconds,
    wall_seconds,
) -> tuple[bool | None, str]:
    """Понял ли сервер num_ctx.

    Если просили больше, чем в карточке модели, а загрузки не было, больший кэш не выделялся.
    """
    honored = None if not isinstance(realized, int) else realized >= requested
    if (
        isinstance(declared, int)
        and requested > declared
        and isinstance(load_seconds, (int, float))
        and load_seconds < 0.05
        and isinstance(wall_seconds, (int, float))
        and wall_seconds < 1.0
    ):
        return False, (
            f"Просили num_ctx {requested}, в карточке модели {declared}. "
            "Повторной загрузки не было, больший кэш не выделялся."
        )
    return honored, ""


def context_boundary(rows: list[dict], slow_wall_seconds: float = SLOW_WALL_SECONDS) -> dict | None:
    """Первый шаг лестницы контекста, который упал или стал заметно медленным.

    Медленно: наше время ожидания (wall) не меньше порога. Порог задаётся заранее,
    сами секунды берутся из замера.
    """
    for row in rows:
        if not row.get("ladder"):
            continue
        status = row.get("status")
        wall = row.get("wall_seconds")
        if status in {"error", "timeout", "unreachable", "running"}:
            kind = "timeout" if status == "timeout" else "failed"
            return _boundary_view(row, kind, wall)
        if row.get("context_honored") is False:
            return _boundary_view(row, "capped", wall)
        if isinstance(wall, (int, float)) and wall >= slow_wall_seconds:
            return _boundary_view(row, "slow", wall)
    return None


def model_size_boundary(models: list[dict]) -> dict:
    loaded = [item for item in models if item.get("loaded")]
    failed = [item for item in models if item.get("attempted") and not item.get("loaded")]

    def size_of(item: dict) -> int:
        value = item.get("disk_size_bytes")
        return value if isinstance(value, int) else -1

    largest = max(loaded, key=size_of) if loaded else None
    first_fail = failed[0] if failed else None
    return {
        "largest_ok_name": None if largest is None else largest.get("name"),
        "largest_ok_disk_size_bytes": None if largest is None else largest.get("disk_size_bytes"),
        "largest_ok_parameter_size": None if largest is None else largest.get("parameter_size") or "",
        "first_failure_name": None if first_fail is None else first_fail.get("name"),
        "first_failure_disk_size_bytes": None if first_fail is None else first_fail.get("disk_size_bytes"),
        "first_failure_parameter_size": None if first_fail is None else first_fail.get("parameter_size") or "",
        "first_failure_error": "" if first_fail is None else (first_fail.get("error") or ""),
        "first_failure_memory": False if first_fail is None else looks_like_memory_error(first_fail.get("error") or ""),
    }


def peak_rss(model: dict) -> tuple[int | None, str | None]:
    """Пик RSS. Запуск, где num_ctx не применился, не подписываем как виновника пика."""
    runs = [run for run in model.get("runs") or [] if isinstance(run.get("peak_rss_bytes"), int)]
    honored = [run for run in runs if run.get("context_honored") is not False]
    pool = honored or runs
    best = None
    best_id = None
    for run in pool:
        value = run.get("peak_rss_bytes")
        if best is None or value > best:
            best = value
            best_id = run.get("id")
    return best, best_id


def max_ps_size(model: dict) -> int | None:
    best = None
    for run in model.get("runs") or []:
        value = run.get("ollama_ps_size_bytes")
        if not isinstance(value, int):
            continue
        if best is None or value > best:
            best = value
    return best


def find_run(model: dict, run_id: str) -> dict | None:
    for run in model.get("runs") or []:
        if run.get("id") == run_id:
            return run
    return None


def matching_pids(proc_root: Path, names: tuple[str, ...] = ("ollama", "llama")) -> list[int]:
    found: list[int] = []
    if not proc_root.is_dir():
        return found
    needles = tuple(name.lower() for name in names)
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            comm = (entry / "comm").read_text(encoding="utf-8", errors="replace").strip().lower()
        except OSError:
            continue
        if any(needle in comm for needle in needles):
            found.append(int(entry.name))
    return sorted(found)


def sum_rss(proc_root: Path, pids: list[int]) -> int:
    total = 0
    for pid in pids:
        try:
            text = (proc_root / str(pid) / "status").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rss = parse_proc_status(text)["vm_rss_bytes"]
        if isinstance(rss, int):
            total += rss
    return total


class MemorySampler:
    """Пока идёт генерация, запоминает пик RSS и минимум MemAvailable."""

    def __init__(self, read_rss, read_available, interval: float = 0.2):
        self.read_rss = read_rss
        self.read_available = read_available
        self.interval = interval
        self.peak_rss = 0
        self.min_available: int | None = None
        self.samples = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> "MemorySampler":
        self._capture()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> dict:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        try:
            self._capture()
        except Exception:
            pass
        return {
            "peak_rss_bytes": self.peak_rss,
            "mem_available_min_bytes": self.min_available,
            "samples": self.samples,
        }

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self._capture()
            except Exception:
                self.samples += 1

    def _capture(self) -> None:
        rss = int(self.read_rss() or 0)
        available = self.read_available()
        self.samples += 1
        if rss > self.peak_rss:
            self.peak_rss = rss
        if isinstance(available, int):
            if self.min_available is None or available < self.min_available:
                self.min_available = available


def normalize_host(value: str) -> str:
    raw = (value or "").strip().rstrip("/")
    if not raw:
        raw = "127.0.0.1:11434"
    if not raw.startswith("http://") and not raw.startswith("https://"):
        raw = "http://" + raw
    return raw


def _boundary_view(row: dict, kind: str, wall) -> dict:
    error = row.get("error") or ""
    return {
        "kind": kind,
        "num_ctx": row.get("num_ctx"),
        "run_id": row.get("id"),
        "note": row.get("note") or "",
        "error": error,
        "memory": looks_like_memory_error(error),
        "wall_seconds": wall if isinstance(wall, (int, float)) else None,
        "prompt_eval_count": row.get("prompt_eval_count"),
        "status": row.get("status"),
        "realized_num_ctx": row.get("realized_num_ctx"),
        "context_note": row.get("context_note") or "",
    }


def _model_key(name: str) -> tuple[str, ...]:
    parts = [part for part in (name or "").strip().split(":") if part]
    if len(parts) >= 2:
        return (parts[0], parts[1])
    if len(parts) == 1:
        return (parts[0],)
    return ()


def _optional_int(value) -> int | None:
    if value is None or value is False or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _status_kib(text: str, field: str) -> int | None:
    prefix = field + ":"
    for line in (text or "").splitlines():
        if not line.startswith(prefix):
            continue
        parts = line.split()
        if len(parts) < 2:
            return None
        try:
            return int(parts[1])
        except ValueError:
            return None
    return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
