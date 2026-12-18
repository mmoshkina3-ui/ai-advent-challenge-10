import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { handleAsk } from "./gate.js";
import { createHub } from "./hub.js";
import { demoConfig, type AppConfig, type CostProfile } from "./config.js";
import { estimateTokens } from "./cost.js";
import { FaultControl } from "./fault.js";
import { Monitor, resolveMonitorDirectory } from "./metrics.js";
import { PendingBook } from "./pending.js";
import { promptTokenEstimate } from "./prompt.js";
import { BriefStore } from "./store.js";

export interface ProfileRun {
  profile: CostProfile;
  requests: number;
  llmCalls: number;
  cacheHits: number;
  cacheMisses: number;
  cacheHitRate: number;
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  costUsd: number;
  latencyMs: { avg: number; p50: number; p95: number };
  promptEstimate: number;
}

export interface BenchmarkReport {
  live: false;
  source: "local-mock";
  note: string;
  questions: string[];
  baseline: ProfileRun;
  optimized: ProfileRun;
  savings: {
    promptTokens: number;
    totalTokens: number;
    costUsd: number;
    promptRatio: number;
    estimateRatio: number;
  };
}

export const BENCHMARK_QUESTIONS = [
  "Сколько брифов со статусом ready и как они называются?",
  "Какие брифы есть в списке?",
  "Как ставить оконный свет для портрета?",
  "Создай бриф. Название: Рассвет в мастерской. Идея: портрет керамистки у окна.",
  "Сколько брифов со статусом ready и как они называются?",
  "Как ставить оконный свет для портрета?",
];

export async function runBenchmark(base?: Partial<AppConfig>): Promise<BenchmarkReport> {
  const config = demoConfig({
    ...base,
    apiKey: "local-benchmark-not-a-secret",
    timeoutMs: 1000,
    maxRetries: 0,
    retryDelayMs: 0,
    userRatePerMin: 1000,
    userRatePerDay: 5000,
    maxConcurrentLlm: 4,
    maxQueueSize: 20,
    budgetDailyUsd: 10,
    circuitThreshold: 50,
  });
  const baseline = await runProfile(config, "baseline");
  const optimized = await runProfile(config, "optimized");
  const promptTokens = round(baseline.promptTokens - optimized.promptTokens);
  const totalTokens = round(baseline.totalTokens - optimized.totalTokens);
  const costUsd = round(baseline.costUsd - optimized.costUsd);
  return {
    live: false,
    source: "local-mock",
    note: "Сравнение посчитано локальной заглушкой по размеру реального промпта. Живой провайдер не вызывался, цифры не выданы за счёт DeepSeek.",
    questions: BENCHMARK_QUESTIONS,
    baseline,
    optimized,
    savings: {
      promptTokens,
      totalTokens,
      costUsd,
      promptRatio: baseline.promptTokens ? round(optimized.promptTokens / baseline.promptTokens) : 0,
      estimateRatio: baseline.promptEstimate ? round(optimized.promptEstimate / baseline.promptEstimate) : 0,
    },
  };
}

async function runProfile(config: AppConfig, profile: CostProfile): Promise<ProfileRun> {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "day34-bench-"));
  const fault = new FaultControl(0);
  const hub = createHub({ ...config, profile });
  hub.controls.profile = profile;
  const monitor = new Monitor({
    directory: resolveMonitorDirectory(directory),
    budgetDailyUsd: config.budgetDailyUsd,
    budgetHourlyUsd: config.budgetHourlyUsd,
    alertErrorRate: config.alertErrorRate,
    alertMinRequests: config.alertMinRequests,
    fault,
  });
  const store = new BriefStore();
  const pending = new PendingBook();
  let calls = 0;
  const fetchImpl: typeof fetch = async (_url, init) => {
    calls += 1;
    const body = JSON.parse(String(init?.body)) as { model?: string; messages?: unknown; tools?: unknown };
    const promptTokens = estimateTokens(JSON.stringify(body.messages ?? "") + JSON.stringify(body.tools ?? ""));
    const content = "Ответ локальной заглушки. Это не живой провайдер.";
    const completionTokens = estimateTokens(content);
    return new Response(JSON.stringify({
      model: body.model || config.modelPrimary,
      usage: { prompt_tokens: promptTokens, completion_tokens: completionTokens, total_tokens: promptTokens + completionTokens },
      choices: [{ message: { role: "assistant", content } }],
    }), { status: 200, headers: { "Content-Type": "application/json" } });
  };
  const durations: number[] = [];
  for (const message of BENCHMARK_QUESTIONS) {
    const started = Date.now();
    await handleAsk({
      request: { message, channel: "web", userId: "bench" },
      config,
      store,
      pending,
      fetchImpl,
      monitor,
      fault,
      hub,
    });
    durations.push(Date.now() - started);
  }
  const summary = monitor.summary("24h");
  if (!summary.ok) throw new Error(summary.error);
  const hits = hub.cache.hits;
  const misses = hub.cache.misses;
  const sorted = [...durations].sort((a, b) => a - b);
  return {
    profile,
    requests: BENCHMARK_QUESTIONS.length,
    llmCalls: calls,
    cacheHits: hits,
    cacheMisses: misses,
    cacheHitRate: hits + misses ? round(hits / (hits + misses)) : 0,
    promptTokens: summary.promptTokens,
    completionTokens: summary.completionTokens,
    totalTokens: summary.totalTokens,
    costUsd: summary.costUsd,
    latencyMs: {
      avg: sorted.length ? Math.round(sorted.reduce((sum, value) => sum + value, 0) / sorted.length) : 0,
      p50: percentile(sorted, 0.5),
      p95: percentile(sorted, 0.95),
    },
    promptEstimate: BENCHMARK_QUESTIONS.reduce((sum, message) => sum + promptTokenEstimate(message, profile), 0),
  };
}

function percentile(sorted: number[], ratio: number): number {
  if (!sorted.length) return 0;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(ratio * sorted.length) - 1));
  return sorted[index] ?? 0;
}

function round(value: number): number {
  return Math.round(value * 1e8) / 1e8;
}

function printReport(report: BenchmarkReport): void {
  const header = ["показатель", "baseline", "optimized", "разница"];
  const rows = [
    ["prompt токены", report.baseline.promptTokens, report.optimized.promptTokens, report.savings.promptTokens],
    ["всего токенов", report.baseline.totalTokens, report.optimized.totalTokens, report.savings.totalTokens],
    ["стоимость USD", report.baseline.costUsd, report.optimized.costUsd, report.savings.costUsd],
    ["вызовы модели", report.baseline.llmCalls, report.optimized.llmCalls, report.baseline.llmCalls - report.optimized.llmCalls],
    ["cache hit rate", report.baseline.cacheHitRate, report.optimized.cacheHitRate, ""],
    ["p50 мс", report.baseline.latencyMs.p50, report.optimized.latencyMs.p50, ""],
    ["p95 мс", report.baseline.latencyMs.p95, report.optimized.latencyMs.p95, ""],
    ["оценка промпта", report.baseline.promptEstimate, report.optimized.promptEstimate, report.baseline.promptEstimate - report.optimized.promptEstimate],
  ];
  const widths = header.map((cell, index) => Math.max(cell.length, ...rows.map((row) => String(row[index]).length)));
  const line = (cells: Array<string | number>) => cells.map((cell, index) => String(cell).padEnd(widths[index] ?? 0)).join("  ");
  console.log(line(header));
  for (const row of rows) console.log(line(row));
  console.log(report.note);
  console.log(`Доля prompt optimized/baseline: ${report.savings.promptRatio}`);
}

async function main(): Promise<void> {
  const report = await runBenchmark();
  printReport(report);
  const file = path.resolve(process.cwd(), "benchmark-local.json");
  fs.writeFileSync(file, `${JSON.stringify(report, null, 2)}\n`);
  console.log(file);
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  main().catch((error: unknown) => {
    console.error(error instanceof Error ? error.message : String(error));
    process.exitCode = 1;
  });
}
