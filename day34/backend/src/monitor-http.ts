import { runBenchmark } from "./benchmark.js";
import type { AppConfig, CostProfile } from "./config.js";
import { isFaultMode, type FaultControl } from "./fault.js";
import type { Hub } from "./hub.js";
import { windowMs, type Monitor } from "./metrics.js";
import { buildObserverReport, runObserver } from "./observer.js";

export interface MonitorDeps {
  config: AppConfig;
  monitor: Monitor;
  fault: FaultControl;
  hub: Hub;
  modelFetch?: typeof fetch;
  monitorFetch?: typeof fetch;
}

export interface RouteResult {
  status: number;
  contentType: string;
  body: string;
}

export async function handleMonitorRoute(method: string, url: URL, body: unknown, deps: MonitorDeps): Promise<RouteResult | null> {
  const path = url.pathname;
  if (method === "GET" && path === "/metrics") {
    return text(200, "text/plain; version=0.0.4; charset=utf-8", deps.monitor.renderMetrics());
  }
  if (method === "GET" && path === "/api/monitoring/meta") {
    return json(200, {
      ok: true,
      prometheusPort: deps.config.prometheusPort,
      grafanaPort: deps.config.grafanaPort,
      prometheusPath: "/prometheus/",
      fault: deps.fault.snapshot(),
    });
  }
  if (method === "GET" && path === "/api/monitoring/summary") {
    const window = url.searchParams.get("window") || "15m";
    const summary = deps.monitor.summary(window);
    return json(summary.ok ? 200 : 400, summary);
  }
  if (method === "GET" && path === "/api/monitoring/requests") {
    const window = url.searchParams.get("window") || "24h";
    const sort = url.searchParams.get("sort");
    const only = url.searchParams.get("only");
    const limit = Number(url.searchParams.get("limit") || "20");
    const listed = deps.monitor.listRequests({
      window,
      sort: sort === "cost" || sort === "latency" || sort === "time" ? sort : "time",
      only: only === "errors" ? "errors" : "all",
      limit: Number.isInteger(limit) ? limit : 20,
    });
    return json(listed.ok ? 200 : 400, listed);
  }
  if (method === "GET" && path === "/api/monitoring/alerts") {
    return alerts(url, deps, false);
  }
  if (method === "GET" && path === "/api/monitoring/fault") {
    return json(200, { ok: true, fault: deps.fault.snapshot() });
  }
  if (method === "POST" && path === "/api/monitoring/fault") {
    const record = asRecord(body);
    if (!isFaultMode(record.mode)) {
      return json(400, { ok: false, error: "Режим поломки: none, llm_error, llm_timeout, llm_down, tool_error или high_latency" });
    }
    let latencyMs: number | undefined;
    if (record.latencyMs !== undefined) {
      if (typeof record.latencyMs !== "number" || !Number.isInteger(record.latencyMs) || record.latencyMs < 0 || record.latencyMs > 30_000) {
        return json(400, { ok: false, error: "latencyMs должен быть целым числом от 0 до 30000" });
      }
      latencyMs = record.latencyMs;
    }
    return json(200, { ok: true, fault: deps.fault.set(record.mode, latencyMs) });
  }
  if (method === "GET" && path === "/api/monitoring/reliability") {
    return json(200, reliabilitySnapshot(deps));
  }
  if (method === "POST" && path === "/api/monitoring/limits") {
    return applyLimits(body, deps);
  }
  if (method === "POST" && path === "/api/monitoring/cache/reset") {
    deps.hub.cache.clear();
    return json(200, { ok: true, cache: { size: deps.hub.cache.size, hits: deps.hub.cache.hits, misses: deps.hub.cache.misses } });
  }
  if (method === "POST" && path === "/api/monitoring/benchmark") {
    const report = await runBenchmark(deps.config);
    return json(200, report);
  }
  if (method === "POST" && path === "/api/observer/ask") {
    const record = asRecord(body);
    const question = typeof record.question === "string" ? record.question.trim() : "";
    if (!question) return json(400, { ok: false, error: "Нужен вопрос" });
    if (question.length > 2000) return json(400, { ok: false, error: "Вопрос длиннее 2000 символов" });
    const window = typeof record.window === "string" && record.window.trim() ? record.window.trim() : "15m";
    if (!windowMs(window)) return json(400, { ok: false, error: "Окно должно быть вида 15m, 1h или 24h" });
    const result = await runObserver({
      question,
      window,
      config: deps.config,
      monitor: deps.monitor,
      fetchImpl: deps.modelFetch,
      monitorFetch: deps.monitorFetch,
    });
    return json(200, result);
  }
  if (method === "GET" && path === "/api/observer/report") {
    const window = url.searchParams.get("window") || "1h";
    const report = await buildObserverReport({
      window,
      config: deps.config,
      monitor: deps.monitor,
      monitorFetch: deps.monitorFetch,
    });
    if (!report.ok) return json(400, report);
    const delivery = await deliver(deps, { source: "day34-observer", kind: "report", ...report.report });
    if (url.searchParams.get("format") === "markdown") {
      return text(200, "text/markdown; charset=utf-8", report.markdown);
    }
    return json(200, { ...report.report, delivery });
  }
  if (method === "GET" && path === "/api/observer/alerts") {
    return alerts(url, deps, true);
  }
  return null;
}

async function alerts(url: URL, deps: MonitorDeps, webhook: boolean): Promise<RouteResult> {
  const window = url.searchParams.get("window") || "15m";
  const result = deps.monitor.alerts(window);
  if (!result.ok) return json(400, result);
  const payload = result;
  if (!webhook) return json(200, payload);
  if (url.searchParams.get("format") === "markdown") {
    const lines = result.alerts.length
      ? result.alerts.map((alert) => `- ${alert.message}`)
      : ["- Срочных алертов нет."];
    return text(200, "text/markdown; charset=utf-8", [`# Алерты за ${window}`, ...lines].join("\n"));
  }
  const delivery = await deliver(deps, { source: "day34-observer", kind: "alerts", window, alerts: result.alerts, fault: result.fault, urgent: result.urgent });
  return json(200, { ...payload, delivery });
}

async function deliver(deps: MonitorDeps, payload: unknown): Promise<{ delivered: boolean; status: number | null; error: string | null }> {
  const url = deps.config.alertWebhookUrl.trim();
  if (!url) return { delivered: false, status: null, error: null };
  const fetchImpl = deps.monitorFetch ?? fetch;
  try {
    const response = await fetchImpl(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload),
    });
    if (!response.ok) return { delivered: false, status: response.status, error: `HTTP ${response.status}` };
    return { delivered: true, status: response.status, error: null };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { delivered: false, status: null, error: message };
  }
}

function reliabilitySnapshot(deps: MonitorDeps): Record<string, unknown> {
  const limits = deps.hub.limiter.snapshot();
  const hits = deps.hub.cache.hits;
  const misses = deps.hub.cache.misses;
  const budget = deps.monitor.currentBudget();
  return {
    ok: true,
    profile: deps.hub.controls.profile,
    cacheEnabled: deps.hub.controls.profile === "optimized",
    cache: {
      enabled: deps.hub.controls.profile === "optimized",
      size: deps.hub.cache.size,
      hits,
      misses,
      hitRate: hits + misses ? hits / (hits + misses) : 0,
      ttlMs: deps.config.cacheTtlMs,
      maxEntries: deps.config.cacheMaxEntries,
    },
    queue: {
      depth: deps.hub.queue.depth,
      inFlight: deps.hub.queue.active,
      rejected: deps.hub.queue.rejected,
      lastWaitMs: deps.hub.queue.lastWaitMs,
      maxConcurrent: deps.config.maxConcurrentLlm,
      maxSize: deps.config.maxQueueSize,
    },
    limits: {
      perMinute: limits.perMinute,
      perDay: limits.perDay,
      budgetUsdDaily: budget.daily,
      budgetUsdHourly: budget.hourly,
      spendTodayUsd: deps.monitor.spendToday(),
      budgetBlocked: deps.hub.stats.budgetBlocked,
      rateLimited: deps.hub.stats.rateLimited,
    },
    circuit: deps.hub.breaker.snapshot(),
    fault: deps.fault.snapshot(),
    tiers: { cheap: deps.hub.stats.tierCheap, primary: deps.hub.stats.tierPrimary },
    degraded: deps.hub.stats.degraded,
  };
}

function applyLimits(body: unknown, deps: MonitorDeps): RouteResult {
  const record = asRecord(body);
  if (record.budgetUsdDaily !== undefined) {
    if (typeof record.budgetUsdDaily !== "number" || !Number.isFinite(record.budgetUsdDaily) || record.budgetUsdDaily < 0 || record.budgetUsdDaily > 1000) {
      return json(400, { ok: false, error: "budgetUsdDaily должен быть числом от 0 до 1000" });
    }
    deps.monitor.setBudget(record.budgetUsdDaily);
  }
  const perMinute = record.perMinute ?? record.userRatePerMin;
  const perDay = record.perDay ?? record.userRatePerDay;
  if (perMinute !== undefined || perDay !== undefined) {
    if (perMinute !== undefined && !isPositiveInt(perMinute, 1000)) {
      return json(400, { ok: false, error: "perMinute должен быть целым числом от 1 до 1000" });
    }
    if (perDay !== undefined && !isPositiveInt(perDay, 100_000)) {
      return json(400, { ok: false, error: "perDay должен быть целым числом от 1 до 100000" });
    }
    const current = deps.hub.limiter.snapshot();
    deps.hub.limiter.setLimits(typeof perMinute === "number" ? perMinute : current.perMinute, typeof perDay === "number" ? perDay : current.perDay);
  }
  if (record.profile !== undefined) {
    if (record.profile !== "baseline" && record.profile !== "optimized") {
      return json(400, { ok: false, error: "profile должен быть baseline или optimized" });
    }
    deps.hub.controls.profile = record.profile as CostProfile;
  }
  return json(200, reliabilitySnapshot(deps));
}

function isPositiveInt(value: unknown, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= max;
}

function json(status: number, body: unknown): RouteResult {
  return { status, contentType: "application/json; charset=utf-8", body: JSON.stringify(body) };
}

function text(status: number, contentType: string, body: string): RouteResult {
  return { status, contentType, body };
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? value as Record<string, unknown> : {};
}
