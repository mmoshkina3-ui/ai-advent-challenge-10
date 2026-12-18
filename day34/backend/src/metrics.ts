import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { randomUUID } from "node:crypto";
import type { TokenUsage } from "./cost.js";
import { roundMoney } from "./cost.js";
import type { FaultControl, FaultMode, FaultSnapshot } from "./fault.js";

export type ErrorType = "llm_error" | "llm_timeout" | "tool_error" | "http_error";

export interface LlmCallRecord {
  durationMs: number;
  httpStatus: number | null;
  status: "ok" | "error";
  errorType: ErrorType | null;
  usage: TokenUsage;
  costUsd: number;
}

export interface ToolCallRecord {
  name: string;
  status: "ok" | "error";
}

export interface RequestRecord {
  id: string;
  ts: string;
  channel: string;
  message: string;
  durationMs: number;
  status: "ok" | "error";
  errorType: ErrorType | null;
  errorMessage: string | null;
  code: string | null;
  retries: number;
  llmCalls: LlmCallRecord[];
  tools: ToolCallRecord[];
  costUsd: number;
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  estimated: boolean;
  faultMode: FaultMode;
}

export interface MonitorOptions {
  directory: string;
  budgetDailyUsd: number;
  budgetHourlyUsd: number;
  alertErrorRate: number;
  alertMinRequests: number;
  fault: FaultControl;
  extraMetrics?: () => string;
}

export interface Summary {
  ok: true;
  window: string;
  from: string;
  to: string;
  requests: number;
  okRequests: number;
  errorRequests: number;
  errorRate: number;
  retries: number;
  costUsd: number;
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  estimatedCalls: number;
  llmCalls: number;
  latencyMs: { avg: number; p50: number; p95: number; max: number };
  tools: Array<{ name: string; ok: number; error: number }>;
  errors: Record<ErrorType, number>;
  spendTodayUsd: number;
  spendHourUsd: number;
  budgetDailyUsd: number;
  budgetHourlyUsd: number;
  fault: FaultSnapshot;
}

export interface Alert {
  id: string;
  severity: "urgent";
  code: "error_rate" | "daily_budget" | "hourly_budget";
  title: string;
  message: string;
  value: number;
  threshold: number;
  window: string;
}

const BUCKETS = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30];
const ERROR_TYPES: ErrorType[] = ["llm_error", "llm_timeout", "tool_error", "http_error"];

export function windowMs(window: string): number | null {
  const match = /^(\d{1,4})(m|h|d)$/.exec(window.trim());
  if (!match) return null;
  const amount = Number(match[1]);
  if (!Number.isInteger(amount) || amount <= 0) return null;
  if (match[2] === "m") return amount * 60_000;
  if (match[2] === "h") return amount * 3_600_000;
  return amount * 86_400_000;
}

export function isFailedRequest(record: RequestRecord): boolean {
  if (record.tools.some((tool) => tool.status === "error")) return true;
  return record.status === "error" && (ERROR_TYPES as string[]).includes(record.errorType || "");
}

export function resolveMonitorDirectory(directory: string | undefined): string {
  const raw = (directory || "").trim();
  if (raw) {
    fs.mkdirSync(raw, { recursive: true });
    return raw;
  }
  return fs.mkdtempSync(path.join(os.tmpdir(), "day34-reliability-"));
}

export class Monitor {
  private readonly log: RequestLog;

  constructor(private readonly options: MonitorOptions) {
    this.log = new RequestLog(path.join(options.directory, "requests.jsonl"));
  }

  record(input: Omit<RequestRecord, "id"> & { id?: string }): RequestRecord {
    const record: RequestRecord = { ...input, id: input.id || randomUUID() };
    this.log.append(record);
    return record;
  }

  all(): RequestRecord[] {
    return this.log.all();
  }

  summary(window: string, now = new Date()): Summary | { ok: false; error: string } {
    const selected = this.select(window, now);
    if ("error" in selected) return { ok: false, error: selected.error };
    return this.buildSummary(window, selected.rows, selected.from, now);
  }

  listRequests(options: {
    window: string;
    sort?: "cost" | "latency" | "time";
    limit?: number;
    only?: "all" | "errors";
    now?: Date;
  }): { ok: true; window: string; requests: RequestRecord[] } | { ok: false; error: string } {
    const now = options.now ?? new Date();
    const selected = this.select(options.window, now);
    if ("error" in selected) return { ok: false, error: selected.error };
    let rows = selected.rows;
    if (options.only === "errors") rows = rows.filter((row) => isFailedRequest(row));
    const sort = options.sort ?? "time";
    const sorted = [...rows].sort((a, b) => compareRequests(a, b, sort));
    const limit = clampLimit(options.limit ?? 20);
    return { ok: true, window: options.window, requests: sorted.slice(0, limit) };
  }

  alerts(window: string, now = new Date()): { ok: true; window: string; alerts: Alert[]; fault: FaultSnapshot; urgent: boolean } | { ok: false; error: string } {
    const summary = this.summary(window, now);
    if (!summary.ok) return summary;
    const alerts = alertsFromSummary(summary, this.options);
    return { ok: true, window, alerts, fault: this.options.fault.snapshot(), urgent: alerts.length > 0 };
  }

  renderMetrics(now = new Date()): string {
    const rows = this.log.all();
    const lines: string[] = [];
    pushCounter(lines, "assistant_requests_total", "Запросы к помощнику", countRequests(rows));
    pushHistogram(lines, "assistant_request_duration_seconds", "Время обработки запроса к помощнику, секунды", rows.map((row) => row.durationMs / 1000));
    pushCounter(lines, "llm_calls_total", "Вызовы модели", countLlm(rows));
    pushHistogram(lines, "llm_call_duration_seconds", "Время одного вызова модели, секунды", rows.flatMap((row) => row.llmCalls.map((call) => call.durationMs / 1000)));
    pushCounter(lines, "llm_tokens_total", "Токены модели", countTokens(rows));
    pushCounter(lines, "llm_cost_usd_total", "Стоимость вызовов модели, USD", [{ labels: {}, value: roundMoney(rows.reduce((sum, row) => sum + row.costUsd, 0)) }]);
    pushCounter(lines, "llm_retries_total", "Повторные попытки вызова модели", [{ labels: {}, value: rows.reduce((sum, row) => sum + row.retries, 0) }]);
    pushCounter(lines, "tool_calls_total", "Вызовы инструментов помощника", countTools(rows));
    pushCounter(lines, "errors_total", "Ошибки по типам", countErrorEvents(rows));
    const today = spendSince(rows, startOfUtcDay(now));
    const hour = spendSince(rows, startOfUtcHour(now));
    pushGauge(lines, "spend_usd_today", "Расход USD с начала суток UTC", today);
    pushGauge(lines, "spend_usd_hour", "Расход USD с начала часа UTC", hour);
    pushGauge(lines, "budget_usd_daily", "Дневной бюджет USD", this.options.budgetDailyUsd);
    pushGauge(lines, "budget_usd_hourly", "Часовой бюджет USD", this.options.budgetHourlyUsd);
    const fault = this.options.fault.snapshot();
    pushGauge(lines, "fault_mode_info", "1 у включённого режима поломки", [
      { labels: { mode: "none" }, value: fault.mode === "none" ? 1 : 0 },
      { labels: { mode: "llm_error" }, value: fault.mode === "llm_error" ? 1 : 0 },
      { labels: { mode: "llm_timeout" }, value: fault.mode === "llm_timeout" ? 1 : 0 },
      { labels: { mode: "llm_down" }, value: fault.mode === "llm_down" ? 1 : 0 },
      { labels: { mode: "tool_error" }, value: fault.mode === "tool_error" ? 1 : 0 },
      { labels: { mode: "high_latency" }, value: fault.mode === "high_latency" ? 1 : 0 },
    ]);
    const extra = this.options.extraMetrics?.().trim();
    if (extra) lines.push(extra);
    return `${lines.join("\n")}\n`;
  }

  spendToday(now = new Date()): number {
    return spendSince(this.log.all(), startOfUtcDay(now));
  }

  currentBudget(): { daily: number; hourly: number } {
    return { daily: this.options.budgetDailyUsd, hourly: this.options.budgetHourlyUsd };
  }

  setBudget(dailyUsd: number, hourlyUsd?: number): void {
    if (Number.isFinite(dailyUsd) && dailyUsd >= 0) this.options.budgetDailyUsd = dailyUsd;
    if (hourlyUsd !== undefined && Number.isFinite(hourlyUsd) && hourlyUsd >= 0) this.options.budgetHourlyUsd = hourlyUsd;
  }

  private select(window: string, now: Date): { rows: RequestRecord[]; from: Date } | { error: string } {
    const ms = windowMs(window);
    if (ms === null) return { error: "Окно должно быть вида 15m, 1h или 24h" };
    const from = new Date(now.getTime() - ms);
    const rows = this.log.all().filter((row) => {
      const ts = Date.parse(row.ts);
      return Number.isFinite(ts) && ts >= from.getTime() && ts <= now.getTime();
    });
    return { rows, from };
  }

  private buildSummary(window: string, rows: RequestRecord[], from: Date, now: Date): Summary {
    const errorRequests = rows.filter((row) => isFailedRequest(row)).length;
    const durations = rows.map((row) => row.durationMs).sort((a, b) => a - b);
    const errors = emptyErrors();
    const events = countErrorEvents(rows);
    for (const item of events) {
      const type = item.labels.type as ErrorType;
      if (errors[type] !== undefined) errors[type] = item.value;
    }
    const toolMap = new Map<string, { name: string; ok: number; error: number }>();
    for (const row of rows) {
      for (const tool of row.tools) {
        const current = toolMap.get(tool.name) ?? { name: tool.name, ok: 0, error: 0 };
        if (tool.status === "error") current.error += 1;
        else current.ok += 1;
        toolMap.set(tool.name, current);
      }
    }
    const llmCalls = rows.reduce((sum, row) => sum + row.llmCalls.length, 0);
    const estimatedCalls = rows.reduce((sum, row) => sum + row.llmCalls.filter((call) => call.usage.estimated).length, 0);
    return {
      ok: true,
      window,
      from: from.toISOString(),
      to: now.toISOString(),
      requests: rows.length,
      okRequests: rows.length - errorRequests,
      errorRequests,
      errorRate: rows.length ? errorRequests / rows.length : 0,
      retries: rows.reduce((sum, row) => sum + row.retries, 0),
      costUsd: roundMoney(rows.reduce((sum, row) => sum + row.costUsd, 0)),
      promptTokens: rows.reduce((sum, row) => sum + row.promptTokens, 0),
      completionTokens: rows.reduce((sum, row) => sum + row.completionTokens, 0),
      totalTokens: rows.reduce((sum, row) => sum + row.totalTokens, 0),
      estimatedCalls,
      llmCalls,
      latencyMs: {
        avg: durations.length ? Math.round(durations.reduce((sum, value) => sum + value, 0) / durations.length) : 0,
        p50: percentile(durations, 0.5),
        p95: percentile(durations, 0.95),
        max: durations.length ? durations[durations.length - 1] : 0,
      },
      tools: [...toolMap.values()].sort((a, b) => b.ok + b.error - (a.ok + a.error) || a.name.localeCompare(b.name)),
      errors,
      spendTodayUsd: spendSince(this.log.all(), startOfUtcDay(now)),
      spendHourUsd: spendSince(this.log.all(), startOfUtcHour(now)),
      budgetDailyUsd: this.options.budgetDailyUsd,
      budgetHourlyUsd: this.options.budgetHourlyUsd,
      fault: this.options.fault.snapshot(),
    };
  }
}

export function alertsFromSummary(summary: Summary, options: Pick<MonitorOptions, "alertErrorRate" | "alertMinRequests" | "budgetDailyUsd" | "budgetHourlyUsd">): Alert[] {
  const alerts: Alert[] = [];
  if (summary.requests >= options.alertMinRequests && summary.errorRate > options.alertErrorRate) {
    alerts.push({
      id: `error-rate-${summary.window}`,
      severity: "urgent",
      code: "error_rate",
      title: "Всплеск доли ошибок",
      message: `Доля ошибок ${(summary.errorRate * 100).toFixed(1)}% выше порога ${(options.alertErrorRate * 100).toFixed(1)}% при ${summary.requests} запросах (минимум ${options.alertMinRequests}) за ${summary.window}.`,
      value: roundMoney(summary.errorRate),
      threshold: options.alertErrorRate,
      window: summary.window,
    });
  }
  if (summary.spendTodayUsd > options.budgetDailyUsd) {
    alerts.push({
      id: "daily-budget",
      severity: "urgent",
      code: "daily_budget",
      title: "Дневной бюджет превышен",
      message: `Расход за сегодня UTC $${summary.spendTodayUsd} больше дневного бюджета $${options.budgetDailyUsd}.`,
      value: summary.spendTodayUsd,
      threshold: options.budgetDailyUsd,
      window: "utc-day",
    });
  }
  if (summary.spendHourUsd > options.budgetHourlyUsd) {
    alerts.push({
      id: "hourly-budget",
      severity: "urgent",
      code: "hourly_budget",
      title: "Часовой бюджет превышен",
      message: `Расход за текущий час UTC $${summary.spendHourUsd} больше часового бюджета $${options.budgetHourlyUsd}.`,
      value: summary.spendHourUsd,
      threshold: options.budgetHourlyUsd,
      window: "utc-hour",
    });
  }
  return alerts;
}

class RequestLog {
  private records: RequestRecord[] = [];

  constructor(private readonly file: string) {
    this.load();
  }

  all(): RequestRecord[] {
    return this.records;
  }

  append(record: RequestRecord): void {
    this.records.push(record);
    let trimmed = false;
    if (this.records.length > 5000) {
      this.records = this.records.slice(-5000);
      trimmed = true;
    }
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    if (trimmed) {
      fs.writeFileSync(this.file, `${this.records.map((item) => JSON.stringify(item)).join("\n")}\n`);
      return;
    }
    fs.appendFileSync(this.file, `${JSON.stringify(record)}\n`);
  }

  private load(): void {
    if (!fs.existsSync(this.file)) return;
    const text = fs.readFileSync(this.file, "utf8");
    for (const line of text.split(/\n/)) {
      if (!line.trim()) continue;
      try {
        const parsed = JSON.parse(line) as RequestRecord;
        if (parsed && typeof parsed.id === "string" && typeof parsed.ts === "string") this.records.push(parsed);
      } catch {
        continue;
      }
    }
    if (this.records.length > 5000) this.records = this.records.slice(-5000);
  }
}

function compareRequests(a: RequestRecord, b: RequestRecord, sort: "cost" | "latency" | "time"): number {
  if (sort === "cost") return b.costUsd - a.costUsd || b.durationMs - a.durationMs;
  if (sort === "latency") return b.durationMs - a.durationMs || b.costUsd - a.costUsd;
  return Date.parse(b.ts) - Date.parse(a.ts);
}

function clampLimit(value: number): number {
  if (!Number.isInteger(value) || value <= 0) return 20;
  return Math.min(50, value);
}

function percentile(sorted: number[], ratio: number): number {
  if (!sorted.length) return 0;
  const index = Math.min(sorted.length - 1, Math.max(0, Math.ceil(ratio * sorted.length) - 1));
  return sorted[index];
}

function emptyErrors(): Record<ErrorType, number> {
  return { llm_error: 0, llm_timeout: 0, tool_error: 0, http_error: 0 };
}

function countRequests(rows: RequestRecord[]): Array<{ labels: Record<string, string>; value: number }> {
  const map = new Map<string, { labels: Record<string, string>; value: number }>();
  const add = (result: string, errorType: string) => {
    const labels = { result, error_type: errorType };
    const key = `${result}|${errorType}`;
    const current = map.get(key) ?? { labels, value: 0 };
    current.value += 1;
    map.set(key, current);
  };
  for (const row of rows) add(row.status, row.errorType ?? "none");
  if (!map.size) add("ok", "none");
  return [...map.values()];
}

function countLlm(rows: RequestRecord[]): Array<{ labels: Record<string, string>; value: number }> {
  const map = new Map<string, { labels: Record<string, string>; value: number }>();
  for (const row of rows) {
    for (const call of row.llmCalls) {
      const labels = { status: call.status, error_type: call.errorType ?? "none" };
      const key = `${labels.status}|${labels.error_type}`;
      const current = map.get(key) ?? { labels, value: 0 };
      current.value += 1;
      map.set(key, current);
    }
  }
  if (!map.size) map.set("ok|none", { labels: { status: "ok", error_type: "none" }, value: 0 });
  return [...map.values()];
}

function countTokens(rows: RequestRecord[]): Array<{ labels: Record<string, string>; value: number }> {
  const map = new Map<string, { labels: Record<string, string>; value: number }>();
  const add = (kind: string, estimated: boolean, value: number) => {
    const labels = { kind, estimated: estimated ? "true" : "false" };
    const key = `${kind}|${labels.estimated}`;
    const current = map.get(key) ?? { labels, value: 0 };
    current.value += value;
    map.set(key, current);
  };
  for (const row of rows) {
    for (const call of row.llmCalls) {
      add("prompt", call.usage.estimated, call.usage.promptTokens);
      add("completion", call.usage.estimated, call.usage.completionTokens);
    }
  }
  if (!map.size) add("prompt", false, 0);
  return [...map.values()];
}

function countTools(rows: RequestRecord[]): Array<{ labels: Record<string, string>; value: number }> {
  const map = new Map<string, { labels: Record<string, string>; value: number }>();
  for (const row of rows) {
    for (const tool of row.tools) {
      const labels = { tool: tool.name || "unknown", status: tool.status };
      const key = `${labels.tool}|${labels.status}`;
      const current = map.get(key) ?? { labels, value: 0 };
      current.value += 1;
      map.set(key, current);
    }
  }
  return [...map.values()];
}

function countErrorEvents(rows: RequestRecord[]): Array<{ labels: Record<string, string>; value: number }> {
  const totals = emptyErrors();
  for (const row of rows) {
    for (const call of row.llmCalls) {
      if (call.status === "error" && call.errorType) totals[call.errorType] += 1;
    }
    for (const tool of row.tools) {
      if (tool.status === "error") totals.tool_error += 1;
    }
  }
  return ERROR_TYPES.map((type) => ({ labels: { type }, value: totals[type] }));
}

function spendSince(rows: RequestRecord[], fromMs: number): number {
  return roundMoney(rows.reduce((sum, row) => {
    const ts = Date.parse(row.ts);
    return Number.isFinite(ts) && ts >= fromMs ? sum + row.costUsd : sum;
  }, 0));
}

function startOfUtcDay(now: Date): number {
  return Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
}

function startOfUtcHour(now: Date): number {
  return Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), now.getUTCHours());
}

function pushCounter(lines: string[], name: string, help: string, series: Array<{ labels: Record<string, string>; value: number }>): void {
  lines.push(`# HELP ${name} ${help}`);
  lines.push(`# TYPE ${name} counter`);
  for (const item of series) lines.push(`${name}${formatLabels(item.labels)} ${formatNumber(item.value)}`);
}

function pushGauge(lines: string[], name: string, help: string, series: Array<{ labels: Record<string, string>; value: number }> | number): void {
  const items = typeof series === "number" ? [{ labels: {}, value: series }] : series;
  lines.push(`# HELP ${name} ${help}`);
  lines.push(`# TYPE ${name} gauge`);
  for (const item of items) lines.push(`${name}${formatLabels(item.labels)} ${formatNumber(item.value)}`);
}

function pushHistogram(lines: string[], name: string, help: string, values: number[]): void {
  lines.push(`# HELP ${name} ${help}`);
  lines.push(`# TYPE ${name} histogram`);
  let sum = 0;
  const counts = BUCKETS.map(() => 0);
  let inf = 0;
  for (const value of values) {
    const safe = Number.isFinite(value) && value > 0 ? value : 0;
    sum += safe;
    inf += 1;
    for (let index = 0; index < BUCKETS.length; index += 1) {
      if (safe <= BUCKETS[index]) counts[index] += 1;
    }
  }
  for (let index = 0; index < BUCKETS.length; index += 1) {
    lines.push(`${name}_bucket${formatLabels({ le: String(BUCKETS[index]) })} ${counts[index]}`);
  }
  lines.push(`${name}_bucket${formatLabels({ le: "+Inf" })} ${inf}`);
  lines.push(`${name}_sum ${formatNumber(sum)}`);
  lines.push(`${name}_count ${inf}`);
}

function formatLabels(labels: Record<string, string>): string {
  const keys = Object.keys(labels).sort();
  if (!keys.length) return "";
  return `{${keys.map((key) => `${key}="${escapeLabel(labels[key] ?? "")}"`).join(",")}}`;
}

function escapeLabel(value: string): string {
  return value.replace(/\\/g, "\\\\").replace(/\n/g, "\\n").replace(/"/g, '\\"');
}

function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return "0";
  return String(Math.round(value * 1e8) / 1e8);
}
