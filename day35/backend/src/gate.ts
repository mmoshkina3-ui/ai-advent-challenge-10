import { randomUUID } from "node:crypto";
import type { AskRequest, AskSuccess } from "@day35/shared";
import type { TurnResult } from "./agent.js";
import { runTurn } from "./agent.js";
import { cacheKey } from "./cache.js";
import { classifyTier, isCacheableQuestion, type ModelTier } from "./classify.js";
import type { AppConfig, CostProfile } from "./config.js";
import { localAnswer } from "./fallback.js";
import type { FaultControl } from "./fault.js";
import type { Hub } from "./hub.js";
import type { Monitor } from "./metrics.js";
import type { PendingBook } from "./pending.js";
import { QueueRejected } from "./queue.js";
import type { ShootPlanService } from "./shoot.js";
import type { BriefStore } from "./store.js";
import { scrubText } from "./tools.js";

export interface GateResponse {
  status: number;
  body: unknown;
  headers?: Record<string, string>;
}

const WRITE_TOOLS = new Set(["create_brief", "update_brief"]);

function secondsWord(value: number): string {
  const mod10 = value % 10;
  const mod100 = value % 100;
  if (mod10 === 1 && mod100 !== 11) return "секунду";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "секунды";
  return "секунд";
}

export async function handleAsk(options: {
  request: AskRequest;
  config: AppConfig;
  store: BriefStore;
  pending: PendingBook;
  fetchImpl?: typeof fetch;
  monitor: Monitor;
  fault: FaultControl;
  hub: Hub;
  plans?: ShootPlanService;
}): Promise<GateResponse> {
  const started = Date.now();
  const userId = (options.request.userId || "anonymous").slice(0, 80);
  const profile: CostProfile = options.request.profile ?? options.hub.controls.profile;
  const limited = options.hub.limiter.check(userId);
  if (!limited.ok) {
    options.hub.stats.rateLimited += 1;
    const scope = limited.window === "minute" ? `в минуту (${limited.limit})` : `за сутки (${limited.limit})`;
    const error = `Слишком много запросов для этого пользователя. Лимит ${scope} уже выбран. Подождите ${limited.retryAfter} ${secondsWord(limited.retryAfter)} и повторите. Список сохранённых брифов по-прежнему открыт.`;
    remember(options, started, "error", null, error, "rate_limited");
    return {
      status: 429,
      headers: { "Retry-After": String(limited.retryAfter) },
      body: { ok: false, code: "rate_limited", error, retryAfterSeconds: limited.retryAfter, limit: limited.window },
    };
  }

  const cacheable = isCacheableQuestion(options.request.message, profile) && !(options.request.history && options.request.history.length);
  const key = cacheKey(options.request.message, options.store.revision());
  if (cacheable) {
    const hit = options.hub.cache.get(key);
    if (hit) {
      const body: AskSuccess = { ...hit, channel: options.request.channel, cached: true, profile };
      options.hub.stats.noteTier(body.modelTier);
      remember(options, started, "ok", null, null, null);
      return { status: 200, body };
    }
  }

  if (options.monitor.spendToday() >= options.monitor.currentBudget().daily) {
    options.hub.stats.budgetBlocked += 1;
    const budget = options.monitor.currentBudget().daily;
    const error = `Дневной бюджет сервиса исчерпан ($${budget}). Новые запросы к модели остановлены. Кэшированные ответы и список брифов по-прежнему работают. Лимит можно поднять на вкладке надёжности.`;
    remember(options, started, "error", null, error, "budget_exceeded");
    return {
      status: 200,
      body: { ok: false, code: "budget_exceeded", status: "budget_exceeded", error },
    };
  }

  const immediate = immediateReason(options.config, options.fault, options.hub);
  if (immediate) return degraded(options, started, profile, immediate, undefined, true);

  const tier = classifyTier(options.request.message, profile);
  let queued: { value: TurnResult; waitMs: number };
  try {
    queued = await options.hub.queue.run(() => runTurn({
      request: options.request,
      config: options.config,
      store: options.store,
      pending: options.pending,
      fetchImpl: options.fetchImpl,
      monitor: options.monitor,
      fault: options.fault,
      profile,
      tier,
      plans: options.plans,
    }));
  } catch (error) {
    if (error instanceof QueueRejected) {
      const errorText = error.reason === "full"
        ? `Очередь к модели переполнена. Подождите ${error.retryAfter} ${secondsWord(error.retryAfter)} и повторите. Сервис не упал, сохранённые брифы открыты.`
        : `Запрос слишком долго ждал очередь к модели. Подождите ${error.retryAfter} ${secondsWord(error.retryAfter)} и повторите.`;
      remember(options, started, "error", null, errorText, "queue_full");
      return {
        status: 503,
        headers: { "Retry-After": String(error.retryAfter) },
        body: { ok: false, code: "queue_full", error: errorText, retryAfterSeconds: error.retryAfter },
      };
    }
    throw error;
  }
  options.hub.stats.noteTier(tier);

  const result = queued.value;
  if (!result.ok) {
    options.hub.breaker.failure();
    return degraded(options, started, profile, result.error, tier, false);
  }
  options.hub.breaker.success();
  const body: AskSuccess = { ...result.body, modelTier: tier, profile, cached: false, degraded: false };
  if (cacheable && !body.pending && !body.tools.some((tool) => WRITE_TOOLS.has(tool.name))) {
    options.hub.cache.set(key, body);
  }
  return { status: 200, body };
}

function immediateReason(config: AppConfig, fault: FaultControl, hub: Hub): string | null {
  if (!config.apiKey) return "На сервере не задан ключ модели";
  if (fault.mode === "llm_down") return "Модель отключена режимом llm_down";
  if (hub.breaker.isOpen()) return "Модель недавно отвечала ошибкой, circuit breaker открыт. Подождите и повторите.";
  return null;
}

function degraded(
  options: { request: AskRequest; store: BriefStore; hub: Hub; monitor: Monitor; fault: FaultControl; config: AppConfig },
  started: number,
  profile: CostProfile,
  reason: string,
  tier: ModelTier | undefined,
  record: boolean,
): GateResponse {
  options.hub.stats.degraded += 1;
  if (tier) options.hub.stats.noteTier(tier);
  const body = localAnswer(options.request.message, options.store, profile, reason, options.request.channel);
  if (record) remember(options, started, "ok", null, reason, "degraded");
  return { status: 200, body };
}

function remember(
  options: { request: AskRequest; monitor: Monitor; fault: FaultControl; config: AppConfig },
  started: number,
  status: "ok" | "error",
  errorType: null,
  errorMessage: string | null,
  code: string | null,
): void {
  options.monitor.record({
    id: randomUUID(),
    ts: new Date().toISOString(),
    channel: options.request.channel,
    message: scrubText(options.request.message, options.config.apiKey).slice(0, 180),
    durationMs: Date.now() - started,
    status,
    errorType,
    errorMessage: errorMessage ? scrubText(errorMessage, options.config.apiKey).slice(0, 400) : null,
    code,
    retries: 0,
    llmCalls: [],
    tools: [],
    costUsd: 0,
    promptTokens: 0,
    completionTokens: 0,
    totalTokens: 0,
    estimated: false,
    faultMode: options.fault.mode,
  });
}
