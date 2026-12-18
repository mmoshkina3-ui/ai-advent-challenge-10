import { randomUUID } from "node:crypto";
import type { AskRequest, AskSuccess, Citation, ErrorCode, PendingChange, ToolTraceItem } from "@day35/shared";
import { classifyTier, type ModelTier } from "./classify.js";
import type { AppConfig, CostProfile, Pricing } from "./config.js";
import { costUsd, roundMoney } from "./cost.js";
import { completeChat, UpstreamError, type ChatAttempt, type ProviderMessage, type ProviderToolCall } from "./deepseek.js";
import { wrapFetch, type FaultControl } from "./fault.js";
import type { LlmCallRecord, Monitor, RequestRecord } from "./metrics.js";
import type { PendingBook } from "./pending.js";
import { buildSystemPrompt } from "./prompt.js";
import { visibleReply } from "./reply.js";
import type { ShootPlanService } from "./shoot.js";
import type { BriefStore } from "./store.js";
import { executeTool, scrubText, toolDefinitions, type ToolOutcome } from "./tools.js";

const ROUNDS = 4;

export type TurnResult =
  | { ok: true; status: 200; body: AskSuccess }
  | { ok: false; status: number; code: ErrorCode; error: string };

export async function runTurn(options: {
  request: AskRequest;
  config: AppConfig;
  store: BriefStore;
  pending: PendingBook;
  fetchImpl?: typeof fetch;
  monitor?: Monitor;
  fault?: FaultControl;
  profile?: CostProfile;
  tier?: ModelTier;
  plans?: ShootPlanService;
}): Promise<TurnResult> {
  const started = Date.now();
  const llmCalls: LlmCallRecord[] = [];
  const toolRows: RequestRecord["tools"] = [];
  let retries = 0;
  const faultMode = options.fault?.mode ?? "none";
  let toolFaultUsed = false;

  const publish = (status: RequestRecord["status"], errorType: RequestRecord["errorType"], errorMessage: string | null, code: string | null) => {
    if (!options.monitor) return;
    const promptTokens = llmCalls.reduce((sum, call) => sum + call.usage.promptTokens, 0);
    const completionTokens = llmCalls.reduce((sum, call) => sum + call.usage.completionTokens, 0);
    const totalTokens = llmCalls.reduce((sum, call) => sum + call.usage.totalTokens, 0);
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
      retries,
      llmCalls,
      tools: toolRows,
      costUsd: roundMoney(llmCalls.reduce((sum, call) => sum + call.costUsd, 0)),
      promptTokens,
      completionTokens,
      totalTokens,
      estimated: llmCalls.some((call) => call.usage.estimated),
      faultMode,
    });
  };

  if (!options.config.apiKey) {
    publish("error", null, "На сервере не задан ключ модели", "no_key");
    return { ok: false, status: 503, code: "no_key", error: "На сервере не задан ключ модели" };
  }

  const profile = options.profile ?? options.config.profile;
  const tier = options.tier ?? classifyTier(options.request.message, profile);
  const pricing = tier === "cheap" ? options.config.cheapPricing : options.config.primaryPricing;
  const built = buildSystemPrompt(options.request.message, profile);
  const citations = dedupe(built.citations);
  const messages: ProviderMessage[] = [
    { role: "system", content: built.text },
    ...(options.request.history ?? []).map((turn) => ({ role: turn.role, content: turn.content })),
    { role: "user", content: options.request.message },
  ];
  const trace: ToolTraceItem[] = [];
  let pendingChange: PendingChange | null = null;
  let lastContent = "";
  let usedModel = tier === "cheap" ? options.config.modelCheap : options.config.modelPrimary;
  const tools = toolDefinitions(profile === "baseline" ? "full" : "compact");
  const fetchImpl = wrapFetch(options.fetchImpl ?? fetch, options.fault);

  try {
    for (let round = 0; round < ROUNDS; round += 1) {
      const turn = await callModel({
        config: options.config,
        tier,
        messages,
        tools,
        fetchImpl,
        onModel: (model) => {
          usedModel = model;
        },
      });
      rememberAttempts(turn.attempts, llmCalls, pricing);
      retries += turn.retries;
      lastContent = turn.content;
      if (!turn.toolCalls.length) break;
      const calls: ProviderToolCall[] = turn.toolCalls.map((call) => ({
        id: call.id,
        type: "function",
        function: { name: call.name, arguments: call.rawArguments },
      }));
      messages.push({ role: "assistant", content: turn.content, tool_calls: calls });
      for (const call of turn.toolCalls) {
        const parsed = parseArguments(call.rawArguments);
        let outcome: ToolOutcome;
        if (options.fault?.mode === "tool_error" && !toolFaultUsed) {
          toolFaultUsed = true;
          const name = call.name || "unknown";
          outcome = {
            ok: false,
            summary: `Сбой инструмента ${name}: включена поломка tool_error`,
            body: { ok: false, error: `fault injection: tool_error (${name})` },
          };
        } else if (!parsed.ok) {
          outcome = {
            ok: false,
            summary: "Аргументы инструмента не JSON. Вызов не выполнен.",
            body: { ok: false, error: "Аргументы инструмента не JSON. Вызов не выполнен." },
          };
        } else {
          outcome = await executeTool(call.name, parsed.value, {
            store: options.store,
            pending: options.pending,
            allowStage: pendingChange === null,
            secret: options.config.apiKey,
            generatePlan: options.plans
              ? async (brief, preset) => (await options.plans!.generate(brief, preset, false, true)).plan
              : undefined,
          });
        }
        if (outcome.pending && !pendingChange) pendingChange = outcome.pending;
        if (outcome.citations) citations.push(...outcome.citations);
        const toolName = call.name || "unknown";
        toolRows.push({ name: toolName, status: outcome.ok ? "ok" : "error" });
        trace.push({ name: toolName, ok: outcome.ok, summary: scrubText(outcome.summary, options.config.apiKey) });
        messages.push({
          role: "tool",
          tool_call_id: call.id,
          content: scrubText(JSON.stringify(outcome.body), options.config.apiKey),
        });
      }
      if (round === ROUNDS - 1) break;
    }
  } catch (error) {
    if (error instanceof UpstreamError) {
      rememberAttempts(error.attempts, llmCalls, pricing);
      retries += Math.max(0, error.attempts.length - 1);
      publish("error", error.kind, error.message, "upstream");
      return { ok: false, status: 502, code: "upstream", error: error.message };
    }
    publish("error", "llm_error", "Не удалось получить ответ модели", "upstream");
    return { ok: false, status: 502, code: "upstream", error: "Не удалось получить ответ модели" };
  }

  const reply = scrubText(visibleReply(lastContent, trace, pendingChange), options.config.apiKey);
  const toolFailed = toolRows.some((tool) => tool.status === "error");
  const toolError = trace.find((item) => !item.ok)?.summary ?? null;
  publish("ok", toolFailed ? "tool_error" : null, toolFailed ? toolError : null, null);
  return {
    ok: true,
    status: 200,
    body: {
      ok: true,
      model: usedModel,
      reply,
      channel: options.request.channel,
      pending: pendingChange,
      tools: trace,
      citations: dedupe(citations),
      modelTier: tier,
      profile,
      cached: false,
      degraded: false,
    },
  };
}

async function callModel(options: {
  config: AppConfig;
  tier: ModelTier;
  messages: ProviderMessage[];
  tools: unknown[];
  fetchImpl: typeof fetch;
  onModel: (model: string) => void;
}): Promise<Awaited<ReturnType<typeof completeChat>>> {
  const models = modelChain(options.config, options.tier);
  let lastError: unknown;
  for (let index = 0; index < models.length; index += 1) {
    const model = models[index] ?? options.config.modelPrimary;
    options.onModel(model);
    try {
      return await completeChat({
        apiKey: options.config.apiKey,
        model,
        url: options.config.apiUrl,
        messages: options.messages,
        tools: options.tools,
        temperature: options.config.temperature,
        maxTokens: options.config.maxTokens,
        timeoutMs: options.config.timeoutMs,
        maxRetries: options.config.maxRetries,
        retryDelayMs: options.config.retryDelayMs,
        fetchImpl: options.fetchImpl,
      });
    } catch (error) {
      lastError = error;
      const canFallback = index < models.length - 1 && error instanceof UpstreamError && isMissingModel(error);
      if (!canFallback) throw error;
    }
  }
  throw lastError instanceof Error ? lastError : new UpstreamError("Не удалось получить ответ модели", "llm_error", []);
}

function modelChain(config: AppConfig, tier: ModelTier): string[] {
  const selected = tier === "cheap" ? config.modelCheap : config.modelPrimary;
  const chain = [selected];
  if (config.modelFallback && !chain.includes(config.modelFallback)) chain.push(config.modelFallback);
  if (tier === "cheap" && config.modelPrimary && !chain.includes(config.modelPrimary)) chain.push(config.modelPrimary);
  return chain;
}

export function isMissingModel(error: UpstreamError): boolean {
  const status = error.attempts.length ? error.attempts[error.attempts.length - 1]?.httpStatus : null;
  if (status !== 400 && status !== 404 && status !== 422) return false;
  return /model|модель/i.test(error.message) && /not exist|not found|does not|unknown|invalid|unsupported|no such|не найден|не существ/i.test(error.message);
}

function rememberAttempts(attempts: ChatAttempt[], target: LlmCallRecord[], pricing: Pricing): void {
  for (const attempt of attempts) {
    target.push({
      durationMs: attempt.durationMs,
      httpStatus: attempt.httpStatus,
      status: attempt.status,
      errorType: attempt.errorType,
      usage: attempt.usage,
      costUsd: costUsd(pricing, attempt.usage),
    });
  }
}

function parseArguments(raw: string): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(raw) };
  } catch {
    return { ok: false };
  }
}

function dedupe(items: Citation[]): Citation[] {
  const seen = new Set<string>();
  const out: Citation[] = [];
  for (const item of items) {
    if (seen.has(item.id)) continue;
    seen.add(item.id);
    out.push(item);
  }
  return out;
}
