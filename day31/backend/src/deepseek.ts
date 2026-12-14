export interface ChatMessage {
  role: "system" | "user";
  content: string;
}

export interface Completion {
  content: string;
  model: string;
  finishReason: string;
}

export class UpstreamError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UpstreamError";
  }
}

export function scrubSecret(text: string, secret: string): string {
  if (!secret || !text) return text || "";
  return text.split(secret).join("[ключ скрыт]");
}

export async function completeChat(options: {
  apiKey: string;
  model: string;
  url: string;
  messages: ChatMessage[];
  temperature: number;
  maxTokens: number;
  timeoutMs: number;
  fetchImpl?: typeof fetch;
}): Promise<Completion> {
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
        temperature: options.temperature,
        max_tokens: options.maxTokens,
        thinking: { type: "disabled" },
        response_format: { type: "json_object" },
      }),
    });
  } catch (error) {
    const aborted = error instanceof Error && error.name === "AbortError";
    const message = error instanceof Error ? error.message : String(error);
    throw new UpstreamError(scrubSecret(aborted ? "Модель не ответила вовремя" : `Нет ответа от модели: ${message}`, options.apiKey));
  } finally {
    clearTimeout(timer);
  }

  const raw = await response.text();
  const hidden = scrubSecret(raw, options.apiKey);
  if (!response.ok) {
    throw new UpstreamError(`Модель ответила HTTP ${response.status}: ${hidden.slice(0, 400)}`);
  }

  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    throw new UpstreamError("Ответ провайдера не JSON");
  }
  if (!body || typeof body !== "object") {
    throw new UpstreamError("Ответ провайдера не объект");
  }
  const record = body as Record<string, unknown>;
  const choice = Array.isArray(record.choices) ? record.choices[0] : undefined;
  const message =
    choice && typeof choice === "object" ? (choice as Record<string, unknown>).message : undefined;
  const content =
    message && typeof message === "object" && typeof (message as Record<string, unknown>).content === "string"
      ? ((message as Record<string, unknown>).content as string)
      : "";
  if (!content.trim()) {
    throw new UpstreamError("В ответе модели нет текста");
  }
  const finish =
    choice && typeof choice === "object" && typeof (choice as Record<string, unknown>).finish_reason === "string"
      ? ((choice as Record<string, unknown>).finish_reason as string)
      : "";
  const model = typeof record.model === "string" && record.model.trim() ? record.model.trim() : options.model;
  return { content: scrubSecret(content.trim(), options.apiKey), model, finishReason: finish };
}
