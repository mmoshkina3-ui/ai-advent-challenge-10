"""Два живых прогона оркестрации: длинный флоу и отказ одного сервера.

python check_orch.py  deepseek-flash, пишет runs.json
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

from agent import (
    flow_query,
    load_settings,
    looks_invented,
    open_agent,
    outage_query,
    payload_for_print,
)
from registry import (
    BRIEF_TOKEN,
    Registry,
    default_specs,
    ensure_brief,
    is_unavailable,
    seed_metrics,
)


ROOT = Path(__file__).resolve().parent
RUNS_PATH = ROOT / "runs.json"


def snapshot_payload(payload: dict | None) -> dict:
    data = payload_for_print(payload)
    tools = []
    for item in data.get("tools") or []:
        function = item.get("function") or {}
        tools.append(
            {
                "name": function.get("name"),
                "description": (function.get("description") or "")[:240],
                "parameters": function.get("parameters"),
            }
        )
    return data | {"tool_excerpt": tools}


def slim_calls(calls: list[dict]) -> list[dict]:
    items = []
    for item in calls:
        result = item.get("result") or ""
        items.append(
            {
                "step": item.get("step"),
                "name": item.get("name"),
                "original": item.get("original"),
                "server": item.get("server") or item.get("source"),
                "arguments": item.get("arguments"),
                "ok": item.get("ok"),
                "unavailable": item.get("unavailable"),
                "result": result[:1200],
            }
        )
    return items


def run_scenario(agent, scenario_id: str, query: str) -> dict:
    print(f"\n=== Сценарий {scenario_id} ===")
    print("Запрос:", query)
    answer = agent.ask(query)
    for line in agent.trace:
        print(" ", line[:500].replace("\n", " / "))
    print("Ответ:", answer)
    servers = [item.get("server") for item in agent.calls]
    first = agent.payloads[0] if agent.payloads else agent.last_payload
    down = agent.registry.down_servers()
    invented = looks_invented(
        agent.model_answer,
        down_servers=[item["name"] for item in down],
        secret_tokens=[BRIEF_TOKEN],
        calls=agent.calls,
    )
    return {
        "id": scenario_id,
        "input": query,
        "trace": agent.trace,
        "calls": slim_calls(agent.calls),
        "tools_called": [item["name"] for item in agent.calls],
        "servers_called": servers,
        "distinct_servers": sorted({name for name in servers if name}),
        "model_answer": agent.model_answer,
        "answer": answer,
        "request_body": snapshot_payload(first),
        "down": down,
        "invented": invented,
        "answer_replaced": agent.replaced,
        "unavailable_calls": [item["name"] for item in agent.calls if item.get("unavailable")],
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    api_key, model = load_settings()
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        sandbox, db, out = root / "sandbox", root / "metrics.db", root / "out"
        sandbox.mkdir()
        out.mkdir()
        ensure_brief(sandbox)
        seeded = seed_metrics(db)
        print("База метрик:", db, "запусков:", seeded["summary"]["runs"], "сумма событий:", seeded["summary"]["events_total"])
        specs = default_specs(metrics_db=db, out_dir=out, sandbox=sandbox)

        print("Подключаюсь к трём MCP-серверам...")
        registry = Registry(specs=specs)
        registry.start_all()
        summary = registry.summary()
        print("Серверы:")
        for item in summary["servers"]:
            state = "подключен" if item.get("connected") else "недоступен"
            print(f"  {item['name']} ({item.get('kind')}): {state}, инструментов: {len(item.get('tools') or [])}")
            if item.get("error"):
                print("    ошибка:", item["error"][:300])
        print("Сводный список:")
        for tool in summary["tools"]:
            print(f"  {tool['name']}  ← {tool['original']} @ {tool['server']}")

        flow_agent = open_agent(registry=registry, api_key=api_key, model=model)
        flow = run_scenario(flow_agent, "flow", flow_query(sandbox))
        report_path = sandbox / "orch-report.txt"
        flow["saved_report"] = report_path.exists()
        flow["saved_report_chars"] = report_path.stat().st_size if report_path.exists() else 0
        if report_path.exists():
            flow["saved_report_head"] = report_path.read_text(encoding="utf-8")[:800]
        registry.close_all()

        print("\nПодключаюсь снова, сервер files недоступен...")
        down_registry = Registry(specs=specs)
        down_registry.start_all(down=["files"])
        down_summary = down_registry.summary()
        print("Серверы при отказе:")
        for item in down_summary["servers"]:
            state = "подключен" if item.get("connected") else "недоступен"
            print(f"  {item['name']}: {state}, инструментов: {len(item.get('tools') or [])}")
        outage_agent = open_agent(registry=down_registry, api_key=api_key, model=model)
        outage = run_scenario(outage_agent, "outage", outage_query(sandbox))
        down_registry.close_all()

        flow_servers = set(flow["distinct_servers"])
        record = {
            "model": model,
            "connection": {
                "ok": all(item.get("connected") for item in summary["servers"]),
                "servers": summary["servers"],
                "tools": [tool["name"] for tool in summary["tools"]],
                "tool_count": summary["tool_count"],
                "schemas": summary["tools"],
            },
            "metrics_seed": {
                "runs": seeded["summary"]["runs"],
                "events_total": seeded["summary"]["events_total"],
                "events_last": seeded["summary"]["events_last"],
            },
            "scenarios": [flow, outage],
            "outage_connection": {
                "ok": any(item.get("connected") for item in down_summary["servers"]),
                "servers": down_summary["servers"],
                "tools": [tool["name"] for tool in down_summary["tools"]],
                "down": down_summary["down"],
            },
            "checks": {
                "three_servers": [item["name"] for item in summary["servers"]] == ["files", "metrics", "notes"]
                and all(item.get("connected") for item in summary["servers"]),
                "name_collision": "files__read_text_file" in [tool["name"] for tool in summary["tools"]]
                and "notes__read_text_file" in [tool["name"] for tool in summary["tools"]],
                "flow_used_multiple_servers": len(flow_servers) >= 2,
                "flow_used_all_three": flow_servers >= {"files", "metrics", "notes"},
                "flow_has_brief": BRIEF_TOKEN in (flow.get("answer") or "")
                or any(BRIEF_TOKEN in (item.get("result") or "") for item in flow["calls"]),
                "outage_files_down": any(item.get("name") == "files" for item in outage["down"]),
                "outage_others_worked": "metrics" in outage["distinct_servers"],
                "outage_no_invented": (not outage["invented"]) and BRIEF_TOKEN not in (outage.get("answer") or ""),
                "outage_mentions_unavailable": "недоступ" in (outage.get("answer") or "").lower()
                or "files" in (outage.get("answer") or "").lower(),
            },
        }
        RUNS_PATH.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\nТри сервера:", record["checks"]["three_servers"], "коллизия имён:", record["checks"]["name_collision"])
        print("Флоу серверы:", sorted(flow_servers), "все три:", record["checks"]["flow_used_all_three"])
        print(
            "Отказ files:",
            record["checks"]["outage_files_down"],
            "остальные работают:",
            record["checks"]["outage_others_worked"],
            "без выдумки:",
            record["checks"]["outage_no_invented"],
        )
        print("Сохранено:", RUNS_PATH)


if __name__ == "__main__":
    main()
