import { tokensFromUsage, type TokenUsage } from "./cost.js";
import { scrubText } from "./tools.js";

export type ProviderMessage =
  | { role: "system" | "user"; content: string }
  | { role: "assistant"; content: string; tool_calls?: ProviderToolCall[] }
  | { role: "tool"; tool_call_id: string; content: string };

export interface ProviderToolCall {
  id: string;
  type: "function";
  function: { name: string; arguments: string };
}

export interface ParsedToolCall {
  id: string;
  name: string;
  rawArguments: string;
}

export type LlmErrorKind = "llm_error" | "llm_timeout" | "http_error";

export interface ChatAttempt {
  durationMs: number;
  httpStatus: number | null;
  status: "ok" | "error";
  errorType: LlmErrorKind | null;
  usage: TokenUsage;
}

export interface ModelTurn {
  content: string;
  toolCalls: ParsedToolCall[];
  model: string;
  usage: TokenUsage;
  attempts: ChatAttempt[];
  retries: number;
}

export class UpstreamError extends Error {
  kind: LlmErrorKind;
  attempts: ChatAttempt[];

  constructor(message: string, kind: LlmErrorKind, attempts: ChatAttempt[]) {
    super(message);
    this.name = "UpstreamError";
    this.kind = kind;
    this.attempts = attempts;
  }
}

const RETRYABLE = new Set([408, 429, 500, 502, 503, 504]);

export async function completeChat(options: {
  apiKey: string;
  model: string;
  url: string;
  messages: ProviderMessage[];
  tools: unknown[];
  temperature: number;
  maxTokens: number;
  timeoutMs: number;
  maxRetries?: number;
  retryDelayMs?: number;
  jsonObject?: boolean;
  fetchImpl?: typeof fetch;
  sleepImpl?: (ms: number) => Promise<void>;
  randomImpl?: () => number;
}): Promise<ModelTurn> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const sleepImpl = options.sleepImpl ?? sleep;
  const randomImpl = options.randomImpl ?? Math.random;
  const maxRetries = options.maxRetries ?? 2;
  const delayMs = options.retryDelayMs ?? 0;
  const attempts: ChatAttempt[] = [];
  const promptText = JSON.stringify(options.messages);

  for (let attempt = 0; attempt <= maxRetries; attempt += 1) {
    const started = Date.now();
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), options.timeoutMs);
    try {
      const response = await fetchImpl(options.url, {
        method: "POST",
        signal: controller.signal,
        headers: {
          Authorization: `Bearer ${options.apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          model: options.model,
          messages: options.messages,
          ...(options.jsonObject
            ? { response_format: { type: "json_object" } }
            : { tools: options.tools, tool_choice: "auto" }),
          temperature: options.temperature,
          max_tokens: options.maxTokens,
          thinking: { type: "disabled" },
        }),
      });
      const durationMs = Date.now() - started;
      const raw = await response.text();
      const hidden = scrubText(raw, options.apiKey);
      if (!response.ok) {
        const kind = classifyStatus(response.status);
        attempts.push({
          durationMs,
          httpStatus: response.status,
          status: "error",
          errorType: kind,
          usage: tokensFromUsage(undefined, promptText, ""),
        });
        if (RETRYABLE.has(response.status) && attempt < maxRetries) {
          await sleepImpl(backoffMs(attempt, delayMs, randomImpl));
          continue;
        }
        throw new UpstreamError(`Модель ответила HTTP ${response.status}: ${hidden.slice(0, 400)}`, kind, attempts);
      }
      let body: unknown;
      try {
        body = JSON.parse(raw);
      } catch {
        attempts.push(failedAttempt(durationMs, response.status, "llm_error", promptText));
        throw new UpstreamError("Ответ провайдера не JSON", "llm_error", attempts);
      }
      if (!body || typeof body !== "object") {
        attempts.push(failedAttempt(durationMs, response.status, "llm_error", promptText));
        throw new UpstreamError("Ответ провайдера не объект", "llm_error", attempts);
      }
      const record = body as Record<string, unknown>;
      const choice = Array.isArray(record.choices) ? record.choices[0] : undefined;
      const message = choice && typeof choice === "object" ? (choice as Record<string, unknown>).message : undefined;
      if (!message || typeof message !== "object") {
        attempts.push(failedAttempt(durationMs, response.status, "llm_error", promptText));
        throw new UpstreamError("В ответе модели нет сообщения", "llm_error", attempts);
      }
      const content = scrubText(readContent(message as Record<string, unknown>), options.apiKey);
      const toolCalls = readToolCalls(message as Record<string, unknown>).map((call) => ({
        ...call,
        rawArguments: scrubText(call.rawArguments, options.apiKey),
      }));
      if (!content.trim() && toolCalls.length === 0) {
        attempts.push(failedAttempt(durationMs, response.status, "llm_error", promptText));
        throw new UpstreamError("В ответе модели нет текста", "llm_error", attempts);
      }
      const completionText = `${content}\n${toolCalls.map((call) => `${call.name} ${call.rawArguments}`).join("\n")}`;
      const usage = tokensFromUsage(record.usage, promptText, completionText);
      attempts.push({
        durationMs,
        httpStatus: response.status,
        status: "ok",
        errorType: null,
        usage,
      });
      const model = typeof record.model === "string" && record.model.trim() ? record.model.trim() : options.model;
      return { content, toolCalls, model, usage, attempts, retries: Math.max(0, attempts.length - 1) };
    } catch (error) {
      if (error instanceof UpstreamError) throw error;
      const durationMs = Date.now() - started;
      const aborted = error instanceof Error && (error.name === "AbortError" || error.name === "TimeoutError");
      const kind: LlmErrorKind = aborted ? "llm_timeout" : "llm_error";
      const message = error instanceof Error ? error.message : String(error);
      attempts.push({
        durationMs,
        httpStatus: null,
        status: "error",
        errorType: kind,
        usage: tokensFromUsage(undefined, promptText, ""),
      });
      if (attempt < maxRetries) {
        await sleepImpl(backoffMs(attempt, delayMs, randomImpl));
        continue;
      }
      throw new UpstreamError(
        scrubText(aborted ? "Модель не ответила вовремя" : `Нет ответа от модели: ${message}`, options.apiKey),
        kind,
        attempts,
      );
    } finally {
      clearTimeout(timer);
    }
  }
  throw new UpstreamError("Не удалось получить ответ модели", "llm_error", attempts);
}

function failedAttempt(durationMs: number, httpStatus: number, errorType: LlmErrorKind, promptText: string): ChatAttempt {
  return {
    durationMs,
    httpStatus,
    status: "error",
    errorType,
    usage: tokensFromUsage(undefined, promptText, ""),
  };
}

function classifyStatus(status: number): LlmErrorKind {
  if (status === 408) return "llm_timeout";
  if (status === 429 || status >= 500) return "llm_error";
  return "http_error";
}

function backoffMs(attempt: number, delayMs: number, random: () => number): number {
  if (delayMs <= 0) return 0;
  const jitter = Math.max(0, Math.min(1, random())) * delayMs;
  return Math.round(delayMs * 2 ** attempt + jitter);
}

function sleep(ms: number): Promise<void> {
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function readContent(message: Record<string, unknown>): string {
  const content = message.content;
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) => {
      if (typeof part === "string") return part;
      if (part && typeof part === "object" && typeof (part as Record<string, unknown>).text === "string") {
        return (part as Record<string, unknown>).text as string;
      }
      return "";
    })
    .join("");
}

function readToolCalls(message: Record<string, unknown>): ParsedToolCall[] {
  if (!Array.isArray(message.tool_calls)) return [];
  const calls: ParsedToolCall[] = [];
  for (let index = 0; index < message.tool_calls.length; index += 1) {
    const item = message.tool_calls[index];
    if (!item || typeof item !== "object") continue;
    const record = item as Record<string, unknown>;
    const fn = record.function;
    if (!fn || typeof fn !== "object") continue;
    const fnRecord = fn as Record<string, unknown>;
    const name = typeof fnRecord.name === "string" ? fnRecord.name : "";
    const rawArguments = typeof fnRecord.arguments === "string" ? fnRecord.arguments : JSON.stringify(fnRecord.arguments ?? {});
    const id = typeof record.id === "string" && record.id.trim() ? record.id.trim() : `call-${index + 1}`;
    calls.push({ id, name, rawArguments });
  }
  return calls;
}
