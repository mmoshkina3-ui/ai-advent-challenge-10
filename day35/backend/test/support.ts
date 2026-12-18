import type { AppConfig } from "../src/config.js";

export const secret = "sk-test-secret-value";

export const config: AppConfig = {
  port: 8785,
  apiKey: secret,
  model: "deepseek-flash",
  apiUrl: "https://api.deepseek.com/chat/completions",
  timeoutMs: 1000,
  temperature: 0.2,
  maxTokens: 400,
  pricing: { inputUsdPerMillion: 0.14, outputUsdPerMillion: 0.28 },
  maxRetries: 2,
  retryDelayMs: 0,
  monitoringDir: "",
  prometheusUrl: "http://127.0.0.1:9090",
  prometheusPort: 9090,
  grafanaPort: 3000,
  budgetDailyUsd: 1,
  budgetHourlyUsd: 0.25,
  alertErrorRate: 0.2,
  alertMinRequests: 3,
  alertWebhookUrl: "",
  faultLatencyMs: 800,
  profile: "optimized",
  modelPrimary: "deepseek-flash",
  modelCheap: "deepseek-flash",
  modelFallback: "deepseek-chat",
  primaryPricing: { inputUsdPerMillion: 0.14, outputUsdPerMillion: 0.28 },
  cheapPricing: { inputUsdPerMillion: 0.14, outputUsdPerMillion: 0.28 },
  cacheTtlMs: 120_000,
  cacheMaxEntries: 50,
  userRatePerMin: 1000,
  userRatePerDay: 5000,
  maxConcurrentLlm: 4,
  maxQueueSize: 20,
  queueTimeoutMs: 5000,
  circuitThreshold: 8,
  circuitCooldownMs: 15_000,
};

export function textReply(content: string): unknown {
  return {
    model: "deepseek-flash",
    choices: [{ finish_reason: "stop", message: { role: "assistant", content } }],
  };
}

export function toolReply(name: string, args: unknown, id = "call-1"): unknown {
  return {
    model: "deepseek-flash",
    choices: [{
      finish_reason: "tool_calls",
      message: {
        role: "assistant",
        content: "",
        tool_calls: [{ id, type: "function", function: { name, arguments: JSON.stringify(args) } }],
      },
    }],
  };
}

export function jsonFetch(handler: (body: Record<string, unknown>, init: RequestInit | undefined) => unknown): typeof fetch {
  return async (_url, init) => {
    const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
    return new Response(JSON.stringify(handler(body, init)), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
}
