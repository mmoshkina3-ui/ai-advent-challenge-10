import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export interface Pricing {
  inputUsdPerMillion: number;
  outputUsdPerMillion: number;
}

export interface AppConfig {
  port: number;
  apiKey: string;
  model: string;
  apiUrl: string;
  timeoutMs: number;
  temperature: number;
  maxTokens: number;
  pricing: Pricing;
  maxRetries: number;
  retryDelayMs: number;
  monitoringDir: string;
  prometheusUrl: string;
  prometheusPort: number;
  grafanaPort: number;
  budgetDailyUsd: number;
  budgetHourlyUsd: number;
  alertErrorRate: number;
  alertMinRequests: number;
  alertWebhookUrl: string;
  faultLatencyMs: number;
}

const FILE_KEYS = [
  "DEEPSEEK_API_KEY",
  "DEEPSEEK_MODEL",
  "LLM_MODEL",
  "DEEPSEEK_API_URL",
  "DEEPSEEK_TIMEOUT_MS",
  "ASSISTANT_TEMPERATURE",
  "ASSISTANT_MAX_TOKENS",
  "BRIEF_TEMPERATURE",
  "BRIEF_MAX_TOKENS",
  "PORT",
  "INPUT_USD_PER_MILLION",
  "OUTPUT_USD_PER_MILLION",
  "LLM_MAX_RETRIES",
  "LLM_RETRY_DELAY_MS",
  "MONITORING_DIR",
  "PROMETHEUS_URL",
  "PROMETHEUS_PORT",
  "GRAFANA_PORT",
  "BUDGET_USD_DAILY",
  "BUDGET_USD_HOURLY",
  "ALERT_ERROR_RATE",
  "ALERT_MIN_REQUESTS",
  "ALERT_WEBHOOK_URL",
  "FAULT_LATENCY_MS",
] as const;

const PLACEHOLDERS = new Set(["", "сюда_ключ", "changeme", "your_key_here"]);

export const DEFAULT_INPUT_USD_PER_MILLION = 0.14;
export const DEFAULT_OUTPUT_USD_PER_MILLION = 0.28;

export function day33RootFrom(metaUrl: string): string {
  return path.resolve(path.dirname(fileURLToPath(metaUrl)), "../..");
}

export function parseEnvFile(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const index = line.indexOf("=");
    const name = line.slice(0, index).trim();
    let value = line.slice(index + 1).trim();
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1);
    }
    if (name) out[name] = value;
  }
  return out;
}

export function readEnvFile(file: string): Record<string, string> {
  if (!fs.existsSync(file)) return {};
  return parseEnvFile(fs.readFileSync(file, "utf8"));
}

function pick(source: Record<string, string | undefined>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const key of FILE_KEYS) {
    const value = source[key];
    if (value !== undefined && value !== "") out[key] = value;
  }
  return out;
}

export function resolveConfig(env: Record<string, string | undefined>, files: Record<string, string>[], root = ""): AppConfig {
  const merged: Record<string, string> = {};
  for (const file of files) Object.assign(merged, pick(file));
  Object.assign(merged, pick(env));

  const apiKeyRaw = (merged.DEEPSEEK_API_KEY || "").trim();
  const apiKey = PLACEHOLDERS.has(apiKeyRaw) ? "" : apiKeyRaw;
  const port = Number(merged.PORT || "8783");
  const monitoringDir = (merged.MONITORING_DIR || "").trim() || (root ? path.join(root, "data", "monitoring") : "");
  return {
    port: Number.isInteger(port) && port > 0 && port < 65536 ? port : 8783,
    apiKey,
    model: (merged.DEEPSEEK_MODEL || merged.LLM_MODEL || "deepseek-flash").trim() || "deepseek-flash",
    apiUrl: (merged.DEEPSEEK_API_URL || "https://api.deepseek.com/chat/completions").trim(),
    timeoutMs: positiveInt(merged.DEEPSEEK_TIMEOUT_MS, 90_000),
    temperature: clampTemp(merged.ASSISTANT_TEMPERATURE || merged.BRIEF_TEMPERATURE, 0.2),
    maxTokens: positiveInt(merged.ASSISTANT_MAX_TOKENS || merged.BRIEF_MAX_TOKENS, 2500),
    pricing: {
      inputUsdPerMillion: nonNegativeNumber(merged.INPUT_USD_PER_MILLION, DEFAULT_INPUT_USD_PER_MILLION),
      outputUsdPerMillion: nonNegativeNumber(merged.OUTPUT_USD_PER_MILLION, DEFAULT_OUTPUT_USD_PER_MILLION),
    },
    maxRetries: nonNegativeInt(merged.LLM_MAX_RETRIES, 2),
    retryDelayMs: nonNegativeInt(merged.LLM_RETRY_DELAY_MS, 200),
    monitoringDir,
    prometheusUrl: (merged.PROMETHEUS_URL || "http://127.0.0.1:9090").trim() || "http://127.0.0.1:9090",
    prometheusPort: hostPort(merged.PROMETHEUS_PORT, 9090),
    grafanaPort: hostPort(merged.GRAFANA_PORT, 3000),
    budgetDailyUsd: nonNegativeNumber(merged.BUDGET_USD_DAILY, 1),
    budgetHourlyUsd: nonNegativeNumber(merged.BUDGET_USD_HOURLY, 0.25),
    alertErrorRate: unitRate(merged.ALERT_ERROR_RATE, 0.2),
    alertMinRequests: positiveInt(merged.ALERT_MIN_REQUESTS, 3),
    alertWebhookUrl: (merged.ALERT_WEBHOOK_URL || "").trim(),
    faultLatencyMs: positiveInt(merged.FAULT_LATENCY_MS, 800),
  };
}

function positiveInt(raw: string | undefined, fallback: number): number {
  const value = Number(raw);
  return Number.isInteger(value) && value > 0 ? value : fallback;
}

function nonNegativeInt(raw: string | undefined, fallback: number): number {
  if (raw === undefined || raw.trim() === "") return fallback;
  const value = Number(raw);
  return Number.isInteger(value) && value >= 0 ? value : fallback;
}

function nonNegativeNumber(raw: string | undefined, fallback: number): number {
  if (raw === undefined || raw.trim() === "") return fallback;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 0) return fallback;
  return value;
}

function unitRate(raw: string | undefined, fallback: number): number {
  const value = nonNegativeNumber(raw, fallback);
  if (value > 1) return fallback;
  return value;
}

function hostPort(raw: string | undefined, fallback: number): number {
  const value = positiveInt(raw, fallback);
  return value < 65536 ? value : fallback;
}

function clampTemp(raw: string | undefined, fallback: number): number {
  if (raw === undefined || raw.trim() === "") return fallback;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 0 || value > 2) return fallback;
  return value;
}

export function loadConfig(metaUrl: string = import.meta.url): AppConfig {
  const root = day33RootFrom(metaUrl);
  const day02 = readEnvFile(path.join(root, "../day02/.env"));
  const local = readEnvFile(path.join(root, ".env"));
  return resolveConfig(process.env, [day02, local], root);
}
