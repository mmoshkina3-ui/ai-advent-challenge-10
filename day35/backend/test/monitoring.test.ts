import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { runTurn } from "../src/agent.js";
import { costUsd, estimateTokens, tokensFromUsage } from "../src/cost.js";
import { FaultControl } from "../src/fault.js";
import { Monitor } from "../src/metrics.js";
import { PendingBook } from "../src/pending.js";
import { createApp } from "../src/server.js";
import { BriefStore } from "../src/store.js";
import { config, secret, textReply, toolReply } from "./support.js";

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

describe("стоимость и токены", () => {
  it("считает USD по тарифу и помечает оценку, если usage нет", () => {
    const pricing = { inputUsdPerMillion: 0.14, outputUsdPerMillion: 0.28 };
    const usage = tokensFromUsage({ prompt_tokens: 1000, completion_tokens: 500, total_tokens: 1500 }, "abc", "def");
    expect(usage.estimated).toBe(false);
    expect(costUsd(pricing, usage)).toBe(0.00028);
    const estimated = tokensFromUsage(undefined, "1234", "");
    expect(estimated.estimated).toBe(true);
    expect(estimated.promptTokens).toBe(estimateTokens("1234"));
    expect(estimated.completionTokens).toBe(0);
  });

  it("берёт usage из ответа модели и пишет его в лог", async () => {
    const monitor = newMonitor();
    const result = await runTurn({
      request: { message: "привет", channel: "web" },
      config: { ...config, maxRetries: 0 },
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fetchImpl: async () => new Response(JSON.stringify({
        model: "deepseek-flash",
        usage: { prompt_tokens: 1000, completion_tokens: 500, total_tokens: 1500 },
        choices: [{ message: { role: "assistant", content: "готово" } }],
      }), { status: 200, headers: { "Content-Type": "application/json" } }),
    });
    expect(result.ok).toBe(true);
    const row = monitor.all()[0];
    expect(row?.estimated).toBe(false);
    expect(row?.promptTokens).toBe(1000);
    expect(row?.completionTokens).toBe(500);
    expect(row?.totalTokens).toBe(1500);
    expect(row?.costUsd).toBe(0.00028);
    expect(row?.retries).toBe(0);
  });

  it("повторяет транзиентную ошибку модели и считает ретраи", async () => {
    const monitor = newMonitor();
    let calls = 0;
    const result = await runTurn({
      request: { message: "посчитай", channel: "web" },
      config: { ...config, maxRetries: 2, retryDelayMs: 0 },
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fetchImpl: async () => {
        calls += 1;
        if (calls < 3) return new Response("временный сбой", { status: 503 });
        return new Response(JSON.stringify({
          model: "deepseek-flash",
          usage: { prompt_tokens: 10, completion_tokens: 4, total_tokens: 14 },
          choices: [{ message: { role: "assistant", content: "готово" } }],
        }), { status: 200 });
      },
    });
    expect(result.ok).toBe(true);
    expect(calls).toBe(3);
    const row = monitor.all()[0];
    expect(row?.retries).toBe(2);
    expect(row?.llmCalls).toHaveLength(3);
    expect(row?.llmCalls.map((call) => call.httpStatus)).toEqual([503, 503, 200]);
    expect(row?.llmCalls[0]?.usage.estimated).toBe(true);
    expect(row?.llmCalls[2]?.usage.estimated).toBe(false);
    expect(row?.status).toBe("ok");
    const metrics = monitor.renderMetrics();
    expect(metrics).toContain("llm_retries_total 2");
    expect(metrics).toContain('llm_calls_total{error_type="llm_error",status="error"} 2');
  });

  it("401 провайдера пишет http_error и не повторяет запрос, обрыв по таймеру пишет llm_timeout", async () => {
    const monitor = newMonitor();
    let calls = 0;
    const denied = await runTurn({
      request: { message: "ключ", channel: "web" },
      config,
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fetchImpl: async () => {
        calls += 1;
        return new Response("unauthorized", { status: 401 });
      },
    });
    expect(denied.ok).toBe(false);
    expect(calls).toBe(1);
    expect(monitor.all()[0]?.errorType).toBe("http_error");
    const aborted = await runTurn({
      request: { message: "долго", channel: "mobile" },
      config: { ...config, maxRetries: 0 },
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fetchImpl: async () => {
        const error = new Error("aborted");
        error.name = "AbortError";
        throw error;
      },
    });
    expect(aborted.ok).toBe(false);
    expect(monitor.all()[1]?.errorType).toBe("llm_timeout");
    expect(monitor.renderMetrics()).toContain('errors_total{type="http_error"} 1');
    expect(monitor.renderMetrics()).toContain('errors_total{type="llm_timeout"} 1');
  });
});

describe("формат /metrics, сводка и алерты", () => {
  it("отдаёт counter, histogram и gauge и помнит лог после перезапуска", async () => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), "day35-log-"));
    const first = open(directory);
    first.record(blank({ costUsd: 2, durationMs: 1800, status: "error", errorType: "llm_error", retries: 1 }));
    first.record(blank({ costUsd: 0.4, durationMs: 50, message: "дешёвый" }));
    const metrics = first.renderMetrics();
    expect(metrics).toContain("# TYPE assistant_requests_total counter");
    expect(metrics).toContain("# TYPE assistant_request_duration_seconds histogram");
    expect(metrics).toContain('assistant_request_duration_seconds_bucket{le="+Inf"} 2');
    expect(metrics).toContain("# TYPE llm_cost_usd_total counter");
    expect(metrics).toContain("# TYPE spend_usd_today gauge");
    expect(metrics).toContain("# TYPE budget_usd_daily gauge");
    expect(metrics).toContain("budget_usd_daily 1");
    expect(metrics).toContain('fault_mode_info{mode="none"} 1');

    const second = open(directory);
    expect(second.all()).toHaveLength(2);
    const summary = second.summary("15m");
    expect(summary.ok).toBe(true);
    if (!summary.ok) return;
    expect(summary.requests).toBe(2);
    expect(summary.errorRequests).toBe(1);
    expect(summary.costUsd).toBe(2.4);
    const expensive = second.listRequests({ window: "15m", sort: "cost", limit: 1 });
    expect(expensive.ok && expensive.requests[0]?.costUsd).toBe(2);
    const slow = second.listRequests({ window: "15m", sort: "latency", limit: 1 });
    expect(slow.ok && slow.requests[0]?.durationMs).toBe(1800);
    const alerts = second.alerts("15m");
    expect(alerts.ok).toBe(true);
    if (!alerts.ok) return;
    expect(alerts.alerts.map((item) => item.code)).not.toContain("error_rate");
    expect(alerts.alerts.map((item) => item.code)).toEqual(expect.arrayContaining(["daily_budget", "hourly_budget"]));
  });

  it("поднимает срочный алерт, когда доля ошибок выше 20% и запросов не меньше 3", () => {
    const monitor = newMonitor();
    for (let index = 0; index < 3; index += 1) {
      monitor.record(blank({ status: "error", errorType: "llm_error", message: `сбой ${index}` }));
    }
    monitor.record(blank({ status: "ok", message: "живой" }));
    const alerts = monitor.alerts("1h");
    expect(alerts.ok).toBe(true);
    if (!alerts.ok) return;
    const rate = alerts.alerts.find((item) => item.code === "error_rate");
    expect(rate?.severity).toBe("urgent");
    expect(rate?.message).toContain("75.0%");
    expect(rate?.message).toContain("4 запросах");
  });

  it("не принимает окно без единицы времени", () => {
    const monitor = newMonitor();
    expect(monitor.summary("15").ok).toBe(false);
  });
});

describe("поломка", () => {
  it("llm_error делает реальные ретраи и пишет 503, не ходя в сеть", async () => {
    let called = false;
    const fault = new FaultControl(0);
    fault.set("llm_error");
    const { port, monitor } = await listen({
      fault,
      fetchImpl: async () => {
        called = true;
        return new Response("сеть", { status: 200 });
      },
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "что с сервисом", channel: "web" }),
    });
    expect(response.status).toBe(200);
    expect(called).toBe(false);
    const body = await response.json() as { degraded?: boolean; reply?: string };
    expect(body.degraded).toBe(true);
    expect(body.reply).toContain("недоступна");
    const row = monitor.all()[0];
    expect(row?.retries).toBe(2);
    expect(row?.errorType).toBe("llm_error");
    expect(row?.llmCalls.every((call) => call.httpStatus === 503)).toBe(true);
    const metrics = await fetch(`http://127.0.0.1:${port}/metrics`);
    expect(metrics.headers.get("content-type")).toContain("text/plain");
    expect(await metrics.text()).toContain('errors_total{type="llm_error"}');
  });

  it("tool_error роняет первый инструмент, high_latency увеличивает время", async () => {
    const directory = fs.mkdtempSync(path.join(os.tmpdir(), "day35-fault-"));
    const fault = new FaultControl(40);
    fault.set("tool_error");
    const monitor = open(directory, fault);
    const toolResult = await runTurn({
      request: { message: "отфильтруй готовые", channel: "web" },
      config,
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fault,
      fetchImpl: sequence([
        toolReply("filter_briefs", { status: "ready" }, "f1"),
        textReply("Готово, вот список."),
      ]),
    });
    expect(toolResult.ok).toBe(true);
    if (!toolResult.ok) return;
    expect(toolResult.body.tools[0]).toMatchObject({ name: "filter_briefs", ok: false });
    expect(toolResult.body.reply).toContain("tool_error");
    expect(monitor.all()[0]?.errorType).toBe("tool_error");

    fault.set("high_latency", 40);
    const slow = await runTurn({
      request: { message: "ещё раз", channel: "web" },
      config: { ...config, maxRetries: 0 },
      store: new BriefStore(),
      pending: new PendingBook(),
      monitor,
      fault,
      fetchImpl: async () => new Response(JSON.stringify(textReply("ок")), { status: 200 }),
    });
    expect(slow.ok).toBe(true);
    expect(monitor.all()[1]?.durationMs).toBeGreaterThanOrEqual(40);
    expect(monitor.all()[1]?.faultMode).toBe("high_latency");
  });

  it("переключает режим через API и отвергает неизвестный", async () => {
    const { port } = await listen();
    const bad = await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "boom" }),
    });
    expect(bad.status).toBe(400);
    const ok = await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "tool_error", latencyMs: 120 }),
    });
    expect(await ok.json()).toMatchObject({ ok: true, fault: { mode: "tool_error", latencyMs: 120 } });
    const current = await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`);
    expect(await current.json()).toMatchObject({ fault: { mode: "tool_error" } });
  });
});

function newMonitor(): Monitor {
  return open(fs.mkdtempSync(path.join(os.tmpdir(), "day35-mon-")));
}

function open(directory: string, fault = new FaultControl(0)): Monitor {
  return new Monitor({
    directory,
    budgetDailyUsd: 1,
    budgetHourlyUsd: 0.25,
    alertErrorRate: 0.2,
    alertMinRequests: 3,
    fault,
  });
}

function blank(patch: Partial<ReturnType<Monitor["all"]>[number]>): Parameters<Monitor["record"]>[0] {
  return {
    ts: new Date().toISOString(),
    channel: "web",
    message: "запрос",
    durationMs: 10,
    status: "ok",
    errorType: null,
    errorMessage: null,
    code: null,
    retries: 0,
    llmCalls: [],
    tools: [],
    costUsd: 0,
    promptTokens: 0,
    completionTokens: 0,
    totalTokens: 0,
    estimated: false,
    faultMode: "none",
    ...patch,
  };
}

function sequence(replies: unknown[]): typeof fetch {
  let step = 0;
  return async () => new Response(JSON.stringify(replies[step++] ?? textReply("хватит")), { status: 200 });
}

async function listen(options: { fetchImpl?: typeof fetch; fault?: FaultControl } = {}): Promise<{ port: number; monitor: Monitor }> {
  const { server, monitor } = createApp({
    config: { ...config, monitoringDir: fs.mkdtempSync(path.join(os.tmpdir(), "day35-http-")) },
    fetchImpl: options.fetchImpl,
    fault: options.fault,
  });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("no port");
  return { port: address.port, monitor };
}
