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

export interface ModelTurn {
  content: string;
  toolCalls: ParsedToolCall[];
  model: string;
}

export class UpstreamError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UpstreamError";
  }
}

export async function completeChat(options: {
  apiKey: string;
  model: string;
  url: string;
  messages: ProviderMessage[];
  tools: unknown[];
  temperature: number;
  maxTokens: number;
  timeoutMs: number;
  fetchImpl?: typeof fetch;
}): Promise<ModelTurn> {
  const fetchImpl = options.fetchImpl ?? fetch;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeoutMs);
  let response: Response;
  try {
    response = await fetchImpl(options.url, {
      method: "POST",
      signal: controller.signal,
      headers: {
        Authorization: `Bearer ${options.apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: options.model,
        messages: options.messages,
        tools: options.tools,
        tool_choice: "auto",
        temperature: options.temperature,
        max_tokens: options.maxTokens,
        thinking: { type: "disabled" },
      }),
    });
  } catch (error) {
    const aborted = error instanceof Error && error.name === "AbortError";
    const message = error instanceof Error ? error.message : String(error);
    throw new UpstreamError(scrubText(aborted ? "Модель не ответила вовремя" : `Нет ответа от модели: ${message}`, options.apiKey));
  } finally {
    clearTimeout(timer);
  }

  const raw = await response.text();
  const hidden = scrubText(raw, options.apiKey);
  if (!response.ok) {
    throw new UpstreamError(`Модель ответила HTTP ${response.status}: ${hidden.slice(0, 400)}`);
  }
  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    throw new UpstreamError("Ответ провайдера не JSON");
  }
  if (!body || typeof body !== "object") throw new UpstreamError("Ответ провайдера не объект");
  const record = body as Record<string, unknown>;
  const choice = Array.isArray(record.choices) ? record.choices[0] : undefined;
  const message = choice && typeof choice === "object" ? (choice as Record<string, unknown>).message : undefined;
  if (!message || typeof message !== "object") throw new UpstreamError("В ответе модели нет сообщения");
  const content = scrubText(readContent(message as Record<string, unknown>), options.apiKey);
  const toolCalls = readToolCalls(message as Record<string, unknown>).map((call) => ({
    ...call,
    rawArguments: scrubText(call.rawArguments, options.apiKey),
  }));
  if (!content.trim() && toolCalls.length === 0) throw new UpstreamError("В ответе модели нет текста");
  const model = typeof record.model === "string" && record.model.trim() ? record.model.trim() : options.model;
  return { content, toolCalls, model };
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
