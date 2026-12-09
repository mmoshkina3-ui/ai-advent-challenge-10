"""Живой прогон дня 28: локальная Ollama и, по флагу, сравнение с deepseek-flash.

Из каталога day28:

    python check_local.py
    python check_local.py --with-cloud
    python check_local.py --model qwen2.5:0.5b
    python check_local.py --reduced sliding
    python check_local.py --rewrite

Без Ollama скрипт не пишет выдуманные числа и не затирает прошлый runs.json.
Ключ облака читается только с --with-cloud.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import paths  # noqa: F401  # ставит day28 в sys.path
from agent import LocalAgent, env_flag, env_int, load_local_env
from ollama import LocalChat, model_present, ollama_reachable, resolve_num_ctx
from report import REPORT_PATH, RUNS_PATH, render
from score import (
    context_loss,
    evaluate_control,
    evaluate_trap,
    kind_table,
    questions,
    summarize_controls,
    summarize_traps,
)
from settings import (
    CLOUD_MODEL,
    DEFAULT_INDEX,
    DEFAULT_MODE,
    DEFAULT_MODEL,
    DEFAULT_REDUCED,
    INDEX_NAMES,
    MAX_ATTEMPTS,
    WEAK_CONTEXT_THRESHOLD,
    CONTEXT_STRATEGIES,
)


def _stdout_utf8() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            return


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Локальный RAG дня 28")
    parser.add_argument("--index", choices=INDEX_NAMES, default=DEFAULT_INDEX)
    parser.add_argument("--model", default=None, help="имя модели Ollama, иначе OLLAMA_MODEL или qwen2.5:3b")
    parser.add_argument("--reduced", choices=CONTEXT_STRATEGIES, default=DEFAULT_REDUCED)
    parser.add_argument("--with-cloud", action="store_true", help="дополнительно спросить deepseek-flash")
    parser.add_argument("--rewrite", action="store_true", help="переформулировать запрос через Ollama")
    parser.add_argument("--compress-model", action="store_true", help="памятку summary собрать моделью Ollama")
    parser.add_argument("--question", default="", help="один вопрос в консоль, runs.json не трогать")
    parser.add_argument("--report-only", action="store_true", help="пересобрать report.md из текущего runs.json")
    parser.add_argument("--num-ctx", type=int, default=None)
    return parser.parse_args(argv)


def _mean_chars(rows: dict[str, dict[str, Any]]) -> float | None:
    values = []
    for row in rows.values():
        context = row.get("context") or {}
        chars = context.get("char_count")
        if isinstance(chars, int):
            values.append(chars)
    if not values:
        return None
    return round(sum(values) / len(values), 1)


def _slim(result: dict[str, Any], scored: dict[str, Any]) -> dict[str, Any]:
    hits = []
    for hit in result.get("hits") or []:
        if not isinstance(hit, dict):
            continue
        hits.append(
            {
                "chunk_id": hit.get("chunk_id"),
                "source": hit.get("source"),
                "section": hit.get("section"),
                "score": hit.get("score"),
                "vector_score": hit.get("vector_score"),
                "lexical_score": hit.get("lexical_score"),
                "text": hit.get("text") or "",
            }
        )
    merged = dict(scored)
    merged.update(
        {
            "raw": result.get("raw") or "",
            "format_errors": result.get("format_errors") or [],
            "attempts": result.get("attempts") or [],
            "search": result.get("search") or {},
            "model": result.get("model"),
            "backend": result.get("backend"),
            "hits": hits,
            "fits_context": result.get("fits_context"),
            "prompt_eval_count": result.get("prompt_eval_count"),
            "num_ctx": result.get("num_ctx"),
            "latency_sec": result.get("latency_sec"),
            "context": result.get("context") or {},
            "unknown": result.get("unknown"),
            "format_ok": result.get("format_ok"),
            "format_retries": result.get("format_retries"),
            "format_attempts": result.get("format_attempts"),
        }
    )
    return merged


def _print_control(qid: str, row: dict[str, Any]) -> None:
    flags = [
        "верно" if row.get("correct") else "неверно",
        _fit_word(row.get("fits_context")),
        "формат" if row.get("format_ok") else "формат нет",
        f"ретраи {row.get('format_retries')}",
    ]
    print(f"  {qid}: {', '.join(flags)}", flush=True)


def _fit_word(value: Any) -> str:
    if value == "fit":
        return "влез"
    if value == "overflow":
        return "не влез"
    if value == "skipped":
        return "без модели"
    return "окно не измерено"


def _open_stack(args: argparse.Namespace) -> dict[str, Any]:
    import bridge

    load_local_env()
    day24_settings = bridge.load_core()["settings"]
    if float(day24_settings.WEAK_CONTEXT_THRESHOLD) != float(WEAK_CONTEXT_THRESHOLD):
        raise SystemExit(
            "Порог дня 28 разъехался с day24.settings.WEAK_CONTEXT_THRESHOLD. "
            "Локальный прогон его не подменяет."
        )
    day26 = bridge.load_day26()
    host = day26["measure"].normalize_host(os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434")
    transport = day26["client"].OllamaClient(host)
    ok, version_or_error = ollama_reachable(transport)
    if not ok:
        raise SystemExit(
            "Ollama не отвечает на "
            f"{host}. Живой прогон не записан. Запустите Ollama и повторите: python check_local.py. "
            f"Причина: {version_or_error}"
        )
    model = args.model or os.environ.get("OLLAMA_MODEL") or DEFAULT_MODEL
    present, names = model_present(transport, model)
    if not present:
        shown = ", ".join(names) if names else "список пуст"
        raise SystemExit(
            f"В Ollama нет модели {model}. Скачайте её командой ollama pull {model}. "
            f"Сейчас есть: {shown}. Числа в отчёт не записаны."
        )
    try:
        search = bridge.load_search()
    except ImportError as error:
        raise SystemExit(
            "Не хватает пакета индекса дня 21 "
            f"({error}). Установите: pip install -r ../day21/requirements.txt"
        ) from error
    try:
        index = search.load_index(args.index)
    except FileNotFoundError as error:
        raise SystemExit(str(error)) from error
    embedder = search.load_embedder()
    retriever = search.open_retriever(
        strategy=args.index,
        mode=DEFAULT_MODE,
        index=index,
        embedder=embedder,
    )
    explicit = args.num_ctx if args.num_ctx else env_int("OLLAMA_NUM_CTX")
    num_ctx, num_ctx_source = resolve_num_ctx(transport, model, explicit)
    timeout_raw = env_int("OLLAMA_TIMEOUT")
    num_predict = env_int("OLLAMA_NUM_PREDICT")
    chat_kwargs: dict[str, Any] = {"num_ctx": num_ctx}
    if timeout_raw:
        chat_kwargs["timeout"] = timeout_raw
    if num_predict:
        chat_kwargs["num_predict"] = num_predict
    chat = LocalChat(model, host=host, transport=transport, **chat_kwargs)
    rewrite = args.rewrite or env_flag("OLLAMA_REWRITE", False)
    hardware = day26["measure"].collect_hardware()
    return {
        "index_obj": index,
        "embedder": embedder,
        "retriever": retriever,
        "chat": chat,
        "transport": transport,
        "model": model,
        "host": host,
        "ollama_version": version_or_error,
        "num_ctx": num_ctx,
        "num_ctx_source": num_ctx_source,
        "rewrite": rewrite,
        "hardware": hardware,
    }


def _agent(stack: dict[str, Any], strategy: str, compress_model: bool) -> LocalAgent:
    return LocalAgent(
        stack["chat"],
        retriever=stack["retriever"],
        strategy=strategy,
        mode=DEFAULT_MODE,
        index_name=stack.get("index_name") or DEFAULT_INDEX,
        rewrite=bool(stack["rewrite"]),
        compress_model=compress_model,
        max_attempts=MAX_ATTEMPTS,
        threshold=WEAK_CONTEXT_THRESHOLD,
        expect_backend="ollama",
    )


def _run_pair(
    stack: dict[str, Any],
    specs: list[dict[str, Any]],
    *,
    trap: bool,
    cloud_agent: LocalAgent | None,
    compress_model: bool,
    reduced_strategy: str,
) -> dict[str, dict[str, dict[str, Any]]]:
    full_agent = _agent(stack, "full", False)
    reduced_agent = _agent(stack, reduced_strategy, compress_model and reduced_strategy == "summary")
    # Поиск один раз, чтобы полное, урезанное и облако видели одни чанки.
    # Переформулировка, если включена, тоже один раз и только в Ollama.
    full_rows: dict[str, dict[str, Any]] = {}
    reduced_rows: dict[str, dict[str, Any]] = {}
    cloud_rows: dict[str, dict[str, Any]] = {}
    for spec in specs:
        hits, meta = full_agent.retrieve(spec["question"])
        full_result = full_agent.answer_from_hits(spec["question"], hits, search_meta=meta)
        full_scored = evaluate_trap(full_result, spec) if trap else evaluate_control(full_result, spec)
        full_rows[spec["id"]] = _slim(full_result, full_scored)
        _print_control(spec["id"], full_rows[spec["id"]])
        if not trap:
            reduced_result = reduced_agent.answer_from_hits(spec["question"], hits, search_meta=meta)
            reduced_scored = evaluate_control(reduced_result, spec)
            reduced_rows[spec["id"]] = _slim(reduced_result, reduced_scored)
            print(f"    урезанный {reduced_strategy}: {'верно' if reduced_scored.get('correct') else 'неверно'}", flush=True)
        if cloud_agent is not None:
            cloud_result = cloud_agent.answer_from_hits(spec["question"], hits, search_meta=meta)
            cloud_scored = evaluate_trap(cloud_result, spec) if trap else evaluate_control(cloud_result, spec)
            cloud_rows[spec["id"]] = _slim(cloud_result, cloud_scored)
            label = "ловушка" if trap else "облако"
            mark = "не знаю" if trap and cloud_scored.get("refused") else ("сочинил" if trap else ("верно" if cloud_scored.get("correct") else "неверно"))
            print(f"    {label}: {mark}", flush=True)
    return {"full": full_rows, "reduced": reduced_rows, "cloud": cloud_rows}


def _open_cloud(model: str) -> tuple[LocalAgent | None, dict[str, Any]]:
    try:
        from cloud import CloudChat, load_cloud_key
    except Exception as error:  # noqa: BLE001
        return None, {"ran": False, "model": model, "reason": f"Облачный модуль не загрузился: {error}"}
    try:
        api_key, loaded_model = load_cloud_key()
    except SystemExit as error:
        return None, {"ran": False, "model": model, "reason": str(error)}
    chosen = os.environ.get("LLM_MODEL") or loaded_model or model
    chat = CloudChat(api_key, chosen)
    agent = LocalAgent(
        chat,
        retriever=None,
        strategy="full",
        rewrite=False,
        compress_model=False,
        max_attempts=MAX_ATTEMPTS,
        threshold=WEAK_CONTEXT_THRESHOLD,
        expect_backend="deepseek",
    )
    return agent, {"ran": True, "model": chosen, "reason": ""}


def run_benchmark(args: argparse.Namespace) -> dict[str, Any]:
    import bridge

    stack = _open_stack(args)
    stack["index_name"] = args.index
    controls, traps = questions()
    cloud_agent = None
    cloud_meta: dict[str, Any] = {"ran": False, "model": CLOUD_MODEL, "reason": "Флаг --with-cloud не передавали."}
    if args.with_cloud:
        cloud_agent, cloud_meta = _open_cloud(CLOUD_MODEL)
        if cloud_agent is None:
            print(cloud_meta.get("reason"), flush=True)
    print(f"Контрольные, индекс {args.index}, модель {stack['model']}, окно {stack['num_ctx']}", flush=True)
    control = _run_pair(
        stack,
        controls,
        trap=False,
        cloud_agent=cloud_agent,
        compress_model=args.compress_model,
        reduced_strategy=args.reduced,
    )
    print("Ловушки", flush=True)
    trap_pack = _run_pair(
        stack,
        traps,
        trap=True,
        cloud_agent=cloud_agent,
        compress_model=False,
        reduced_strategy=args.reduced,
    )
    control_summary = summarize_controls(list(control["full"].values()))
    reduced_summary = summarize_controls(list(control["reduced"].values()))
    trap_summary = summarize_traps(list(trap_pack["full"].values()))
    cloud_control_summary = summarize_controls(list(control["cloud"].values())) if cloud_meta.get("ran") else None
    cloud_trap_summary = summarize_traps(list(trap_pack["cloud"].values())) if cloud_meta.get("ran") else None
    loss = context_loss(control["full"], control["reduced"])
    built = bridge.load_core()["clock"].now_moscow()
    rewrite_note = (
        "Переформулировка в этом прогоне включена и идёт в Ollama, не в DeepSeek."
        if stack["rewrite"]
        else "Переформулировка в этом прогоне выключена. Поиск дня 23 идёт по исходному вопросу."
    )
    payload = {
        "live_run": True,
        "complete": True,
        "built_at": built,
        "model": stack["model"],
        "ollama_version": stack["ollama_version"],
        "ollama_host": stack["host"],
        "num_ctx": stack["num_ctx"],
        "num_ctx_source": stack["num_ctx_source"],
        "index": args.index,
        "embedding_model": getattr(stack["embedder"], "model_name", ""),
        "mode": DEFAULT_MODE,
        "weak_context_threshold": WEAK_CONTEXT_THRESHOLD,
        "max_attempts": MAX_ATTEMPTS,
        "reduced_strategy": args.reduced,
        "compress_model": bool(args.compress_model),
        "host": stack["hardware"],
        "rewrite": {"local_choice": "ollama" if stack["rewrite"] else "disabled", "note": rewrite_note},
        "cloud": cloud_meta,
        "control_full": control["full"],
        "control_reduced": control["reduced"],
        "traps_full": trap_pack["full"],
        "control_cloud": control["cloud"] if cloud_meta.get("ran") else None,
        "traps_cloud": trap_pack["cloud"] if cloud_meta.get("ran") else None,
        "summary": {
            "control_full": control_summary,
            "control_reduced": reduced_summary,
            "traps_full": trap_summary,
            "control_cloud": cloud_control_summary,
            "traps_cloud": cloud_trap_summary,
            "context_loss": loss,
            "kinds": kind_table(control["full"], control["cloud"] if cloud_meta.get("ran") else None),
            "full_chars_mean": _mean_chars(control["full"]),
            "reduced_chars_mean": _mean_chars(control["reduced"]),
        },
        "fit_rule": "prompt_eval_count < num_ctx -> влез; больше или равно -> не влез",
    }
    return payload


def run_one(args: argparse.Namespace) -> int:
    stack = _open_stack(args)
    stack["index_name"] = args.index
    strategy = "full" if args.reduced == DEFAULT_REDUCED else args.reduced
    agent = _agent(stack, strategy, args.compress_model and strategy == "summary")
    result = agent.ask(args.question)
    view = {
        "answer": result.get("answer"),
        "unknown": result.get("unknown"),
        "format_ok": result.get("format_ok"),
        "format_retries": result.get("format_retries"),
        "fits_context": result.get("fits_context"),
        "prompt_eval_count": result.get("prompt_eval_count"),
        "num_ctx": result.get("num_ctx"),
        "latency_sec": result.get("latency_sec"),
        "sources": result.get("sources"),
        "quotes": result.get("quotes"),
        "format_errors": result.get("format_errors"),
    }
    print(json.dumps(view, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    _stdout_utf8()
    args = parse_args(argv)
    if args.report_only:
        if not RUNS_PATH.is_file():
            print("Нет runs.json", flush=True)
            return 2
        payload = json.loads(RUNS_PATH.read_text(encoding="utf-8"))
        REPORT_PATH.write_text(render(payload), encoding="utf-8")
        print(f"Отчёт обновлён из {RUNS_PATH.name}", flush=True)
        return 0
    try:
        if args.question.strip():
            return run_one(args)
        payload = run_benchmark(args)
    except SystemExit as error:
        # SystemExit из проверок Ollama и ключа: текст уже в исключении, файл не трогаем.
        message = error.code if isinstance(error.code, str) else ""
        if message:
            print(message, flush=True)
        return 2
    RUNS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render(payload), encoding="utf-8")
    summary = payload["summary"]["control_full"]
    loss = payload["summary"]["context_loss"]
    traps = payload["summary"]["traps_full"]
    print(
        f"Полный контекст: верных {summary.get('correct')}/{summary.get('total')}, "
        f"влезло {summary.get('fit')}, не влезло {summary.get('overflow')}, "
        f"повторов формата {summary.get('format_retries')}.",
        flush=True,
    )
    print(
        f"Урезание убрало верных: {loss.get('lost_count')}. "
        f"Ловушки: не знаю {traps.get('refused')}, сочинил {traps.get('invented')}.",
        flush=True,
    )
    print(f"Записаны {RUNS_PATH.name} и {REPORT_PATH.name}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
