import http from "node:http";
import { afterEach, describe, expect, it } from "vitest";
import { normalizeQuestion } from "../src/cache.js";
import { classifyTier } from "../src/classify.js";
import { promptTokenEstimate } from "../src/prompt.js";
import { createApp } from "../src/server.js";
import { config, textReply } from "./support.js";

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

describe("кэш, промпт и маршрут моделей", () => {
  it("повторный вопрос берётся из кэша, а подтверждение сбрасывает его", async () => {
    let calls = 0;
    const { port, store } = await listen(async () => {
      calls += 1;
      return json(textReply("Готовых брифов два: керамистка и улица."));
    });
    const first = await ask(port, "Сколько брифов со статусом ready?");
    const second = await ask(port, "  СКОЛЬКО   брифов со статусом ready? ");
    expect(first.status).toBe(200);
    expect(second.status).toBe(200);
    expect(calls).toBe(1);
    const secondBody = await second.json() as { cached?: boolean; modelTier?: string };
    expect(secondBody.cached).toBe(true);
    expect(secondBody.modelTier).toBe("cheap");
    const created = await ask(port, "Создай бриф. Название: Рассвет. Идея: портрет у окна.");
    const pending = await created.json() as { pending?: { actionId: string } | null };
    if (pending.pending?.actionId) {
      await fetch(`http://127.0.0.1:${port}/api/assistant/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ actionId: pending.pending.actionId, decision: "confirm" }),
      });
    } else {
      store.create({ title: "Рассвет", idea: "портрет у окна" }, "b-new");
      await fetch(`http://127.0.0.1:${port}/api/monitoring/cache/reset`, { method: "POST" });
    }
    const beforeThird = calls;
    const third = await ask(port, "Сколько брифов со статусом ready?");
    expect(third.status).toBe(200);
    const thirdBody = await third.json() as { cached?: boolean };
    expect(thirdBody.cached).not.toBe(true);
    expect(calls).toBe(beforeThird + 1);
  });

  it("сжатый промпт короче полного и не тащит всю базу на вопрос про число", () => {
    const question = "Сколько брифов со статусом ready?";
    const full = promptTokenEstimate(question, "baseline");
    const compact = promptTokenEstimate(question, "optimized");
    expect(compact).toBeLessThan(full * 0.6);
    expect(normalizeQuestion("  Сколько   Брифов ")).toBe("сколько брифов");
  });

  it("про свет берёт один-два фрагмента, про число брифов не берёт справочник", async () => {
    const seen: string[] = [];
    const { port } = await listen(async (_url, init) => {
      const body = JSON.parse(String(init?.body)) as { messages?: Array<{ content?: string }> };
      seen.push(body.messages?.[0]?.content ?? "");
      return json(textReply("Ответ."));
    });
    await ask(port, "Сколько брифов со статусом ready?");
    const countPrompt = seen[0] ?? "";
    expect(countPrompt).not.toContain("[light-window]");
    await ask(port, "Как ставить оконный свет для портрета?");
    const lightPrompt = seen[1] ?? "";
    expect(lightPrompt).toContain("[light-window]");
    expect(lightPrompt).toContain("боковой оконный свет");
    expect((lightPrompt.match(/\[[a-z]+-[a-z]+\]/g) ?? []).length).toBeLessThanOrEqual(2);
  });

  it("простые вопросы идут в cheap, создание и многошаговый запрос в primary", async () => {
    expect(classifyTier("Сколько готовых брифов?", "optimized")).toBe("cheap");
    expect(classifyTier("Как ставить оконный свет?", "optimized")).toBe("cheap");
    expect(classifyTier("Создай бриф про рассвет", "optimized")).toBe("primary");
    expect(classifyTier("Сначала посчитай брифы, потом покажи фильтр", "optimized")).toBe("primary");
    expect(classifyTier("Сколько брифов?", "baseline")).toBe("primary");
    const models: string[] = [];
    const { port } = await listen(async (_url, init) => {
      const body = JSON.parse(String(init?.body)) as { model?: string };
      models.push(body.model || "");
      return json(textReply("Ответ."));
    }, { ...config, modelCheap: "cheap-model", modelPrimary: "primary-model", modelFallback: "primary-model" });
    const cheap = await ask(port, "Сколько брифов?");
    const primary = await ask(port, "Создай бриф. Название: Ночь. Идея: портрет.");
    expect((await cheap.json() as { modelTier?: string }).modelTier).toBe("cheap");
    expect((await primary.json() as { modelTier?: string }).modelTier).toBe("primary");
    expect(models[0]).toBe("cheap-model");
    expect(models.at(-1)).toBe("primary-model");
  });

  it("если основной модели нет у провайдера, берётся запасная", async () => {
    const models: string[] = [];
    const { port } = await listen(async (_url, init) => {
      const body = JSON.parse(String(init?.body)) as { model?: string };
      models.push(body.model || "");
      if (body.model === "missing-model") {
        return new Response(JSON.stringify({ error: { message: "The model does not exist" } }), { status: 400 });
      }
      return json(textReply("Запасная модель ответила."));
    }, { ...config, modelPrimary: "missing-model", modelCheap: "missing-model", modelFallback: "deepseek-flash", profile: "baseline" });
    const response = await ask(port, "Сколько брифов?", "baseline");
    expect(response.status).toBe(200);
    expect(models).toEqual(["missing-model", "deepseek-flash"]);
  });
});

describe("лимиты, бюджет, очередь и отказы", () => {
  it("лимит пользователя отвечает 429 и Retry-After", async () => {
    const { port } = await listen(async () => json(textReply("ок")), { ...config, userRatePerMin: 2, userRatePerDay: 10 });
    const headers = { "Content-Type": "application/json", "X-User-Id": "limited" };
    const first = await ask(port, "Сколько брифов?", undefined, headers);
    const second = await ask(port, "Какие брифы есть в списке?", undefined, headers);
    const third = await ask(port, "Как ставить оконный свет?", undefined, headers);
    expect(first.status).toBe(200);
    expect(second.status).toBe(200);
    expect(third.status).toBe(429);
    expect(Number(third.headers.get("retry-after"))).toBeGreaterThan(0);
    const body = await third.json() as { error?: string; code?: string };
    expect(body.code).toBe("rate_limited");
    expect(body.error).toContain("Подождите");
  });

  it("нулевой бюджет не зовёт модель, но кэш и список брифов живы", async () => {
    let calls = 0;
    const { port } = await listen(async () => {
      calls += 1;
      return json(textReply("В списке четыре брифа."));
    });
    await ask(port, "Какие брифы есть в списке?");
    const set = await fetch(`http://127.0.0.1:${port}/api/monitoring/limits`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ budgetUsdDaily: 0 }),
    });
    expect(set.status).toBe(200);
    const blocked = await ask(port, "Сколько брифов со статусом draft?");
    const blockedBody = await blocked.json() as { code?: string; status?: string; error?: string };
    expect(blocked.status).toBe(200);
    expect(blockedBody.code).toBe("budget_exceeded");
    expect(blockedBody.status).toBe("budget_exceeded");
    expect(blockedBody.error).toContain("бюджет");
    expect(calls).toBe(1);
    const cached = await ask(port, "Какие брифы есть в списке?");
    expect((await cached.json() as { cached?: boolean }).cached).toBe(true);
    expect(calls).toBe(1);
    const briefs = await fetch(`http://127.0.0.1:${port}/api/briefs`);
    expect(briefs.status).toBe(200);
    expect(((await briefs.json()) as { briefs: unknown[] }).briefs).toHaveLength(4);
  });

  it("очередь принимает лишние запросы и на переполнении отвечает 503", async () => {
    let release: (() => void) | null = null;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const { port } = await listen(async () => {
      await gate;
      return json(textReply("ок"));
    }, { ...config, maxConcurrentLlm: 1, maxQueueSize: 1, queueTimeoutMs: 2000 });
    const pending = Promise.all([
      ask(port, "Сколько брифов? один"),
      ask(port, "Сколько брифов? два"),
      ask(port, "Сколько брифов? три"),
    ]);
    await wait(40);
    const open = await fetch(`http://127.0.0.1:${port}/api/monitoring/reliability`);
    const snapshot = await open.json() as { queue?: { depth?: number; inFlight?: number } };
    expect((snapshot.queue?.inFlight ?? 0) + (snapshot.queue?.depth ?? 0)).toBeGreaterThan(0);
    release?.();
    const results = await pending;
    const statuses = results.map((item) => item.status).sort();
    expect(statuses.filter((status) => status === 200).length).toBe(2);
    expect(statuses).toContain(503);
    const rejected = results.find((item) => item.status === 503);
    expect(rejected?.headers.get("retry-after")).toBeTruthy();
    const body = await rejected!.json() as { error?: string };
    expect(body.error?.toLowerCase()).toContain("очеред");
  });

  it("зависший вызов обрывается по таймауту, повторяется и уходит в резервный ответ", async () => {
    const { port, monitor } = await listen(async () => json(textReply("не должен вызваться")), {
      ...config,
      timeoutMs: 40,
      maxRetries: 1,
      retryDelayMs: 0,
    });
    await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "llm_timeout" }),
    });
    const response = await ask(port, "Сколько готовых брифов?");
    expect(response.status).toBe(200);
    const body = await response.json() as { degraded?: boolean; reply?: string };
    expect(body.degraded).toBe(true);
    expect(body.reply).toContain("недоступна");
    expect(body.reply).toContain("2");
    const row = monitor.all().find((item) => item.retries > 0);
    expect(row?.retries).toBe(1);
    expect(row?.errorType).toBe("llm_timeout");
  });

  it("llm_down отвечает по данным сервиса и не зовёт модель", async () => {
    let calls = 0;
    const { port } = await listen(async () => {
      calls += 1;
      return json(textReply("нет"));
    });
    await fetch(`http://127.0.0.1:${port}/api/monitoring/fault`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "llm_down" }),
    });
    const response = await ask(port, "Как ставить оконный свет для портрета?");
    expect(response.status).toBe(200);
    expect(calls).toBe(0);
    const body = await response.json() as { degraded?: boolean; reply?: string; citations?: Array<{ id: string }> };
    expect(body.degraded).toBe(true);
    expect(body.reply).toContain("недоступна");
    expect(body.reply).toContain("боковой оконный свет");
    expect(body.citations?.map((item) => item.id)).toContain("light-window");
  });

  it("метрики и сравнение baseline против optimized", async () => {
    const { port } = await listen(async () => json(textReply("ок")));
    await ask(port, "Сколько брифов?");
    await ask(port, "Сколько брифов?");
    const metrics = await fetch(`http://127.0.0.1:${port}/metrics`);
    const text = await metrics.text();
    for (const name of [
      "day34_cache_hits_total",
      "day34_cache_misses_total",
      "cache_hits_total",
      "cache_misses_total",
      "rate_limited_total",
      "budget_blocked_total",
      "degraded_responses_total",
      "queue_depth",
      "queue_in_flight",
      "queue_wait_ms",
      "queue_rejected_total",
      "model_tier_requests_total",
    ]) {
      expect(text).toContain(name);
    }
    expect(text).toMatch(/day34_cache_hits_total \d+/);
    const { runBenchmark } = await import("../src/benchmark.js");
    const report = await runBenchmark();
    expect(report.live).toBe(false);
    expect(report.optimized.promptTokens).toBeLessThan(report.baseline.promptTokens);
    expect(report.optimized.cacheHits).toBeGreaterThan(0);
    expect(report.baseline.cacheHits).toBe(0);
  });
});

async function listen(fetchImpl?: typeof fetch, next = config): Promise<{ port: number; store: ReturnType<typeof createApp>["store"]; monitor: ReturnType<typeof createApp>["monitor"] }> {
  const { server, store, monitor } = createApp({ config: next, fetchImpl });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  return { port: address(server), store, monitor };
}

function address(server: http.Server): number {
  const value = server.address();
  if (!value || typeof value === "string") throw new Error("нет порта");
  return value.port;
}

function ask(port: number, message: string, profile?: "baseline" | "optimized", headers?: Record<string, string>): Promise<Response> {
  return fetch(`http://127.0.0.1:${port}/api/assistant`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-User-Id": "qa", ...headers },
    body: JSON.stringify({ message, channel: "web", profile }),
  });
}

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
