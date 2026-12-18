import { randomUUID } from "node:crypto";
import type { AskRequest, AskSuccess, Citation, ErrorCode, PendingChange, ToolTraceItem } from "@day33/shared";
import type { AppConfig } from "./config.js";
import { costUsd, roundMoney } from "./cost.js";
import { completeChat, UpstreamError, type ChatAttempt, type ProviderMessage, type ProviderToolCall } from "./deepseek.js";
import { wrapFetch, type FaultControl } from "./fault.js";
import { KNOWLEDGE } from "./knowledge.js";
import type { LlmCallRecord, Monitor, RequestRecord } from "./metrics.js";
import type { PendingBook } from "./pending.js";
import { retrieve } from "./rag.js";
import { visibleReply } from "./reply.js";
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

  const hits = retrieve(options.request.message, KNOWLEDGE, 3);
  const citations = dedupe(hits.map((hit) => ({ id: hit.id, title: hit.title })));
  const messages: ProviderMessage[] = [
    { role: "system", content: systemPrompt(hits) },
    ...(options.request.history ?? []).map((turn) => ({ role: turn.role, content: turn.content })),
    { role: "user", content: options.request.message },
  ];
  const trace: ToolTraceItem[] = [];
  let pendingChange: PendingChange | null = null;
  let lastContent = "";
  const tools = toolDefinitions();
  const fetchImpl = wrapFetch(options.fetchImpl ?? fetch, options.fault);

  try {
    for (let round = 0; round < ROUNDS; round += 1) {
      const turn = await completeChat({
        apiKey: options.config.apiKey,
        model: options.config.model,
        url: options.config.apiUrl,
        messages,
        tools,
        temperature: options.config.temperature,
        maxTokens: options.config.maxTokens,
        timeoutMs: options.config.timeoutMs,
        maxRetries: options.config.maxRetries,
        retryDelayMs: options.config.retryDelayMs,
        fetchImpl,
      });
      rememberAttempts(turn.attempts, llmCalls, options.config);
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
          outcome = executeTool(call.name, parsed.value, {
            store: options.store,
            pending: options.pending,
            allowStage: pendingChange === null,
            secret: options.config.apiKey,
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
      rememberAttempts(error.attempts, llmCalls, options.config);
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
      model: options.config.model,
      reply,
      channel: options.request.channel,
      pending: pendingChange,
      tools: trace,
      citations: dedupe(citations),
    },
  };
}

function rememberAttempts(attempts: ChatAttempt[], target: LlmCallRecord[], config: AppConfig): void {
  for (const attempt of attempts) {
    target.push({
      durationMs: attempt.durationMs,
      httpStatus: attempt.httpStatus,
      status: attempt.status,
      errorType: attempt.errorType,
      usage: attempt.usage,
      costUsd: costUsd(config.pricing, attempt.usage),
    });
  }
}

function systemPrompt(hits: { id: string; title: string; text: string }[]): string {
  const fragments = hits.length
    ? hits.map((hit) => `[${hit.id}] ${hit.title}\n${hit.text}`).join("\n\n")
    : "Подходящих фрагментов нет. Не выдумывай правило справочника.";
  return [
    "Ты помощник внутри сервиса брифов фотосъёмки. Отвечай по-русски, коротко и по делу.",
    "Данные брифов есть только в инструментах. Сам список не помни и не выдумывай.",
    "Чтобы найти, отфильтровать, посчитать или открыть бриф, вызови инструмент и дождись результата.",
    "Чтобы создать или изменить бриф, тоже вызови инструмент. Сервер не запишет изменение, пока человек не нажмёт подтверждение.",
    "Если инструмент вернул applied:false или needs_confirmation, скажи, что запись ещё не сделана.",
    "Если для создания нет названия и идеи, не вызывай create_brief. Спроси, чего не хватает.",
    "Если неясно, какой бриф менять и какое поле, не вызывай update_brief. Спроси.",
    "Если инструмент вернул ok:false, сообщи текст ошибки. Не подставляй число, свет, кадры или название вместо ответа.",
    "Про свет, локацию, кадры и правила съёмки опирайся на фрагменты ниже. Назови id фрагмента, если он пригодился.",
    "",
    "Фрагменты справочника:",
    fragments,
  ].join("\n");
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
