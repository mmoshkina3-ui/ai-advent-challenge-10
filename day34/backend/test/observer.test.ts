import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { FaultControl } from "../src/fault.js";
import { Monitor } from "../src/metrics.js";
import { composeAnswer, executeObserverTool, runObserver } from "../src/observer.js";
import { queryPrometheus } from "../src/prometheus.js";
import { createApp } from "../src/server.js";
import { config, secret, textReply } from "./support.js";

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

describe("наблюдатель", () => {
  it("ходит в Prometheus по /api/v1/query и /api/v1/query_range", async () => {
    const seen: string[] = [];
    const fetchImpl: typeof fetch = async (input) => {
      seen.push(String(input));
      return new Response(JSON.stringify({ status: "success", data: { resultType: "vector", result: [] } }), { status: 200 });
    };
    const instant = await queryPrometheus({
      baseUrl: "http://prometheus.test:9090",
      fetchImpl,
      query: { query: "up" },
    });
    const range = await queryPrometheus({
      baseUrl: "http://prometheus.test:9090/",
      fetchImpl,
      query: { query: "up", range: true, start: "10", end: "20", step: "5" },
    });
    expect(instant.ok).toBe(true);
    expect(range.ok).toBe(true);
    expect(seen[0]).toBe("http://prometheus.test:9090/api/v1/query?query=up");
    expect(seen[1]).toContain("/api/v1/query_range?");
    expect(seen[1]).toContain("query=up");
    expect(seen[1]).toContain("start=10");
    expect(seen[1]).toContain("step=5");
  });

  it("без ключа отвечает по инструментам и не выдумывает цифры", async () => {
    const monitor = seeded();
    const seen: string[] = [];
    const result = await runObserver({
      question: "Что происходит с сервисом?",
      window: "15m",
      config: { ...config, apiKey: "" },
      monitor,
      monitorFetch: async (input) => {
        seen.push(String(input));
        return new Response(JSON.stringify({ status: "success", data: { result: [{ value: [0, "0"] }] } }), { status: 200 });
      },
    });
    expect(result.usedModel).toBe(false);
    expect(result.tools.map((tool) => tool.name)).toEqual(expect.arrayContaining([
      "get_monitoring_summary",
      "get_alert_status",
      "get_recent_errors",
      "query_prometheus",
    ]));
    expect(seen.some((url) => url.includes("/api/v1/query"))).toBe(true);
    expect(result.answer).toContain("С ошибкой: 3");
    expect(result.answer).toContain("Включена поломка llm_error");
    expect(result.answer).not.toContain("999999");
  });

  it("модель выбирает инструменты, а выдуманное число в её тексте не попадает в ответ", async () => {
    const monitor = seeded();
    let step = 0;
    const result = await runObserver({
      question: "Что происходит с сервисом?",
      window: "15m",
      config,
      monitor,
      fetchImpl: async () => {
        step += 1;
        if (step === 1) {
          return new Response(JSON.stringify(toolsReply([
            ["get_monitoring_summary", { window: "15m" }],
            ["get_recent_errors", { window: "15m", limit: 5 }],
            ["get_alert_status", { window: "15m" }],
            ["query_prometheus", { query: "sum(rate(assistant_requests_total[5m]))" }],
          ])), { status: 200 });
        }
        return new Response(JSON.stringify(textReply("ошибок ровно 999999")), { status: 200 });
      },
      monitorFetch: async () => new Response(JSON.stringify({ status: "success", data: { result: [] } }), { status: 200 }),
    });
    expect(result.usedModel).toBe(true);
    expect(result.note).toBeNull();
    expect(result.tools.map((tool) => tool.name)).toEqual([
      "get_monitoring_summary",
      "get_recent_errors",
      "get_alert_status",
      "query_prometheus",
    ]);
    expect(result.answer).toContain("С ошибкой: 3");
    expect(result.answer).toContain("llm_error");
    expect(result.answer).not.toContain("999999");
    expect(step).toBe(2);
  });

  it("по HTTP диагностирует поломку llm_error и шлёт сводку на webhook", async () => {
    const seen: string[] = [];
    let webhook: { kind?: string; urgent?: boolean } | null = null;
    let modelStep = 0;
    const fault = new FaultControl(0);
    const { port } = await listen({
      fault,
      config: { ...config, alertWebhookUrl: "http://webhook.test/hook" },
      fetchImpl: async () => {
        modelStep += 1;
        if (modelStep === 1) {
          return new Response(JSON.stringify(toolsReply([
            ["get_monitoring_summary", { window: "15m" }],
            ["get_recent_errors", { window: "15m" }],
            ["get_alert_status", { window: "15m" }],
            ["query_prometheus", { query: "sum(rate(errors_total[5m]))" }],
          ])), { status: 200 });
        }
        return new Response(JSON.stringify(textReply("ошибок ровно 999999")), { status: 200 });
      },
      monitorFetch: async (input, init) => {
        const url = String(input);
        seen.push(url);
        if (init?.method === "POST") {
          webhook = JSON.parse(String(init.body)) as { kind?: string; urgent?: boolean };
          return new Response("ok", { status: 200 });
        }
        return new Response(JSON.stringify({ status: "success", data: { result: [] } }), { status: 200 });
      },
    });
    const switched = await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "llm_error" }),
    });
    expect(switched.status).toBe(200);
    for (let index = 0; index < 3; index += 1) {
      const failed = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: "Сколько готовых брифов?", channel: "web" }),
      });
      expect(failed.status).toBe(200);
      const failedBody = await failed.json() as { degraded?: boolean; reply?: string };
      expect(failedBody.degraded).toBe(true);
      expect(failedBody.reply).toContain("недоступна");
    }
    expect(modelStep).toBe(0);
    const asked = await fetch(`http://127.0.0.1:${port}/api/observer/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: "Что происходит с сервисом?", window: "15m" }),
    });
    const answer = await asked.json() as { answer: string; tools: Array<{ name: string }> };
    expect(asked.status).toBe(200);
    expect(answer.tools.map((tool) => tool.name)).toContain("query_prometheus");
    expect(answer.tools.map((tool) => tool.name)).toContain("get_recent_errors");
    expect(answer.answer).toContain("Включена поломка llm_error");
    expect(answer.answer).toContain("С ошибкой: 3");
    expect(answer.answer).not.toContain("999999");
    expect(seen.some((url) => url.includes("/api/v1/query") && url.includes("errors_total"))).toBe(true);

    const alerts = await fetch(`http://127.0.0.1:${port}/api/observer/alerts?window=15m`);
    const alertBody = await alerts.json() as { urgent: boolean; delivery: { delivered: boolean }; alerts: Array<{ code: string }> };
    expect(alertBody.urgent).toBe(true);
    expect(alertBody.alerts.some((item) => item.code === "error_rate")).toBe(true);
    expect(alertBody.delivery.delivered).toBe(true);
    expect(webhook).toMatchObject({ kind: "alerts", urgent: true });

    const report = await fetch(`http://127.0.0.1:${port}/api/observer/report?window=15m&format=markdown`);
    expect(report.headers.get("content-type")).toContain("text/markdown");
    const markdown = await report.text();
    expect(markdown).toContain("С ошибкой: 3");
    expect(markdown).not.toContain(secret);
  });

  it("пустой инструмент не подменяет сводку выдумкой", async () => {
    const monitor = seeded();
    const run = await executeObserverTool({
      name: "get_expensive_requests",
      args: { window: "15m", limit: 1 },
      window: "15m",
      monitor,
      config,
      fetchImpl: fetch,
    });
    expect(run.ok).toBe(true);
    const answer = composeAnswer("сколько стоит", [run]);
    expect(answer).toContain("$");
    expect(answer).not.toContain("999999");
  });
});

function seeded(): Monitor {
  const fault = new FaultControl(0);
  fault.set("llm_error");
  const monitor = new Monitor({
    directory: fs.mkdtempSync(path.join(os.tmpdir(), "day34-obs-")),
    budgetDailyUsd: 1,
    budgetHourlyUsd: 0.25,
    alertErrorRate: 0.2,
    alertMinRequests: 3,
    fault,
  });
  for (let index = 0; index < 3; index += 1) {
    monitor.record({
      ts: new Date().toISOString(),
      channel: "web",
      message: "Сколько готовых брифов?",
      durationMs: 30,
      status: "error",
      errorType: "llm_error",
      errorMessage: "Модель ответила HTTP 503: fault injection: llm_error",
      code: "upstream",
      retries: 2,
      llmCalls: [],
      tools: [],
      costUsd: 0.00001,
      promptTokens: 8,
      completionTokens: 0,
      totalTokens: 8,
      estimated: true,
      faultMode: "llm_error",
    });
  }
  return monitor;
}

function toolsReply(calls: Array<[string, unknown]>): unknown {
  return {
    model: "deepseek-flash",
    choices: [{
      finish_reason: "tool_calls",
      message: {
        role: "assistant",
        content: "",
        tool_calls: calls.map(([name, args], index) => ({
          id: `obs-${index + 1}`,
          type: "function",
          function: { name, arguments: JSON.stringify(args) },
        })),
      },
    }],
  };
}

async function listen(options: {
  fault?: FaultControl;
  fetchImpl?: typeof fetch;
  monitorFetch?: typeof fetch;
  config?: typeof config;
}): Promise<{ port: number }> {
  const { server } = createApp({
    config: { ...(options.config ?? config), monitoringDir: fs.mkdtempSync(path.join(os.tmpdir(), "day34-obs-http-")) },
    fetchImpl: options.fetchImpl,
    monitorFetch: options.monitorFetch,
    fault: options.fault,
  });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("no port");
  return { port: address.port };
}
