import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { runBenchmark } from "./benchmark.js";
import { demoConfig } from "./config.js";
import { createApp } from "./server.js";

interface Sample {
  status: number;
  ms: number;
  cached?: boolean;
  degraded?: boolean;
  code?: string;
  retryAfter?: string | null;
}

async function main(): Promise<void> {
  const notes: string[] = [];
  const problems: string[] = [];
  const mark = (ok: boolean, text: string) => {
    notes.push(`${ok ? "OK" : "FAIL"} ${text}`);
    if (!ok) problems.push(text);
  };

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "day35-load-"));
  let delayMs = 30;
  let calls = 0;
  const config = demoConfig({
    apiKey: "local-loadtest-not-a-secret",
    monitoringDir: directory,
    timeoutMs: 1000,
    maxRetries: 1,
    retryDelayMs: 0,
    maxConcurrentLlm: 2,
    maxQueueSize: 6,
    queueTimeoutMs: 4000,
    userRatePerMin: 50,
    userRatePerDay: 200,
    budgetDailyUsd: 5,
    profile: "optimized",
    circuitThreshold: 20,
  });
  const { server, fault } = createApp({
    config,
    fetchImpl: async () => {
      calls += 1;
      await wait(delayMs);
      return new Response(JSON.stringify({
        model: "deepseek-flash",
        usage: { prompt_tokens: 80, completion_tokens: 12, total_tokens: 92 },
        choices: [{ message: { role: "assistant", content: "Локальная заглушка нагрузки." } }],
      }), { status: 200, headers: { "Content-Type": "application/json" } });
    },
  });
  const port = await listen(server);
  const base = `http://127.0.0.1:${port}`;

  const burstMessages = [
    "Сколько брифов со статусом ready?",
    "Сколько брифов со статусом ready?",
    "Сколько брифов со статусом ready?",
    "Какие брифы есть в списке?",
    "Как ставить оконный свет для портрета?",
    "Какие брифы есть в списке?",
    "Как ставить оконный свет для портрета?",
    "Сколько брифов со статусом ready?",
  ];
  const burst = await Promise.all(burstMessages.map((message, index) => ask(base, message, `user-${index % 4}`)));
  const latencies = burst.map((item) => item.ms).sort((a, b) => a - b);
  const success = burst.filter((item) => item.status === 200).length;
  const hits = burst.filter((item) => item.cached).length;
  const repeated = await ask(base, "Сколько брифов со статусом ready?", "user-0");
  mark(success === burst.length, `параллельный залп: ${success}/${burst.length} ответов HTTP 200`);
  mark(repeated.cached === true, `повтор после залпа взят из кэша, в самом залпе попаданий ${hits}`);
  mark(latencies.length > 0, `p50 ${percentile(latencies, 0.5)} мс, p95 ${percentile(latencies, 0.95)} мс`);

  delayMs = 200;
  const flood = await Promise.all(Array.from({ length: 12 }, (_, index) => ask(base, `Сколько всего брифов? повтор ${index}`, `flood-${index}`)));
  delayMs = 20;
  const rejected = flood.filter((item) => item.status === 503);
  const accepted = flood.filter((item) => item.status === 200);
  mark(accepted.length > 0 && rejected.length > 0, `очередь приняла ${accepted.length} и вернула 503 для ${rejected.length}`);
  mark(rejected.every((item) => item.retryAfter), "у 503 есть заголовок Retry-After");

  const limited = await fetch(`${base}/api/monitoring/limits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ perMinute: 2 }),
  });
  mark(limited.status === 200, "лимит в минуту переключен на 2");
  const rateSamples = [];
  for (let index = 0; index < 3; index += 1) {
    rateSamples.push(await ask(base, `Короткий вопрос ${index}`, "rate-user"));
  }
  const blocked = rateSamples.find((item) => item.status === 429);
  mark(Boolean(blocked?.retryAfter), "лимит пользователя отвечает 429 и Retry-After");
  await fetch(`${base}/api/monitoring/limits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ perMinute: 50 }),
  });

  const budget = await fetch(`${base}/api/monitoring/limits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ budgetUsdDaily: 0 }),
  });
  mark(budget.status === 200, "дневной бюджет для проверки поставлен в 0");
  const before = calls;
  const blockedBudget = await ask(base, "Сколько брифов со статусом draft?", "budget-user");
  mark(blockedBudget.status === 200 && blockedBudget.code === "budget_exceeded", "новый запрос к модели остановлен статусом budget_exceeded");
  mark(calls === before, "при исчерпанном бюджете модель не вызывалась");
  const cached = await ask(base, "Сколько брифов со статусом ready?", "budget-user");
  mark(cached.status === 200 && cached.cached === true, "кэшированный ответ работает при нулевом бюджете");
  const briefs = await fetch(`${base}/api/briefs`);
  const briefBody = await briefs.json() as { briefs?: unknown[] };
  mark(briefs.status === 200 && (briefBody.briefs?.length ?? 0) === 4, "GET /api/briefs открыт при нулевом бюджете");
  await fetch(`${base}/api/monitoring/limits`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ budgetUsdDaily: 5 }),
  });

  const down = await fetch(`${base}/api/monitoring/fault`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ mode: "llm_down" }),
  });
  mark(down.status === 200, "режим llm_down включен");
  const callsBeforeDown = calls;
  const degraded = await ask(base, "Сколько готовых брифов?", "down-user");
  mark(degraded.status === 200 && degraded.degraded === true, "при отключенной модели ответ 200 и degraded");
  mark((degraded.reply || "").includes("недоступна"), "текст прямо говорит, что модель недоступна и данные из сервиса");
  mark((degraded.reply || "").includes("2"), "резервный ответ называет реальное число готовых брифов");
  mark(calls === callsBeforeDown, "llm_down не обращается к модели");
  fault.set("none");

  const comparison = await runBenchmark();
  mark(comparison.optimized.promptTokens < comparison.baseline.promptTokens, `optimized prompt ${comparison.optimized.promptTokens} меньше baseline ${comparison.baseline.promptTokens}`);
  mark(comparison.optimized.costUsd <= comparison.baseline.costUsd, `стоимость optimized $${comparison.optimized.costUsd} не выше baseline $${comparison.baseline.costUsd}`);
  mark(comparison.live === false, "сравнение помечено как локальная заглушка, не как живой прогон");

  const reliability = await fetch(`${base}/api/monitoring/reliability`);
  const snapshot = await reliability.json() as { cache?: { hits?: number }; queue?: { rejected?: number } };
  const metrics = await fetch(`${base}/metrics`);
  const metricsText = await metrics.text();
  mark(metricsText.includes("day35_cache_hits_total") && metricsText.includes("cache_hits_total"), "метрики кэша есть в /metrics");
  mark(metricsText.includes("day35_queue_depth") && metricsText.includes("queue_rejected_total"), "метрики очереди есть в /metrics");
  mark((snapshot.cache?.hits ?? 0) >= 1, `снимок надёжности видит попадания кэша: ${snapshot.cache?.hits ?? 0}`);

  const report = {
    live: false,
    source: "local-mock",
    note: "Нагрузка прогнана локальной заглушкой модели. DEEPSEEK_API_KEY не использовался, ответы провайдера не выдуманы.",
    burst: {
      requests: burst.length,
      success,
      cacheHits: hits,
      repeatCached: repeated.cached === true,
      p50: percentile(latencies, 0.5),
      p95: percentile(latencies, 0.95),
    },
    queue: { accepted: accepted.length, rejected: rejected.length, rejectedMetric: snapshot.queue?.rejected ?? null },
    comparison: {
      baselinePromptTokens: comparison.baseline.promptTokens,
      optimizedPromptTokens: comparison.optimized.promptTokens,
      baselineCostUsd: comparison.baseline.costUsd,
      optimizedCostUsd: comparison.optimized.costUsd,
      optimizedCacheHitRate: comparison.optimized.cacheHitRate,
    },
    checks: notes,
  };
  const file = path.resolve(process.cwd(), "loadtest-local.json");
  fs.writeFileSync(file, `${JSON.stringify(report, null, 2)}\n`);
  for (const line of notes) console.log(line);
  console.log(file);
  server.close();
  if (problems.length) {
    console.error(problems.join("\n"));
    process.exitCode = 1;
  }
}

async function ask(base: string, message: string, userId: string): Promise<Sample & { reply?: string }> {
  const started = Date.now();
  const response = await fetch(`${base}/api/assistant`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-User-Id": userId },
    body: JSON.stringify({ message, channel: "web" }),
  });
  const body = await response.json() as { cached?: boolean; degraded?: boolean; code?: string; reply?: string };
  return {
    status: response.status,
    ms: Date.now() - started,
    cached: body.cached === true,
    degraded: body.degraded === true,
    code: typeof body.code === "string" ? body.code : undefined,
    retryAfter: response.headers.get("retry-after"),
    reply: body.reply,
  };
}

function listen(server: http.Server): Promise<number> {
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      if (!address || typeof address === "string") throw new Error("нет порта");
      resolve(address.port);
    });
  });
}

function percentile(sorted: number[], ratio: number): number {
  if (!sorted.length) return 0;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(ratio * sorted.length) - 1));
  return sorted[index] ?? 0;
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  main().catch((error: unknown) => {
    console.error(error instanceof Error ? error.message : String(error));
    process.exitCode = 1;
  });
}
