import type { AskRequest, AskSuccess, Citation, ErrorCode, PendingChange, ToolTraceItem } from "@day32/shared";
import type { AppConfig } from "./config.js";
import { completeChat, UpstreamError, type ProviderMessage, type ProviderToolCall } from "./deepseek.js";
import { KNOWLEDGE } from "./knowledge.js";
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
}): Promise<TurnResult> {
  if (!options.config.apiKey) {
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
        fetchImpl: options.fetchImpl,
      });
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
        const outcome: ToolOutcome = parsed.ok
          ? executeTool(call.name, parsed.value, {
              store: options.store,
              pending: options.pending,
              allowStage: pendingChange === null,
              secret: options.config.apiKey,
            })
          : {
              ok: false,
              summary: "Аргументы инструмента не JSON. Вызов не выполнен.",
              body: { ok: false, error: "Аргументы инструмента не JSON. Вызов не выполнен." },
            };
        if (outcome.pending && !pendingChange) pendingChange = outcome.pending;
        if (outcome.citations) citations.push(...outcome.citations);
        trace.push({ name: call.name || "unknown", ok: outcome.ok, summary: scrubText(outcome.summary, options.config.apiKey) });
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
      return { ok: false, status: 502, code: "upstream", error: error.message };
    }
    return { ok: false, status: 502, code: "upstream", error: "Не удалось получить ответ модели" };
  }

  const reply = scrubText(visibleReply(lastContent, trace, pendingChange), options.config.apiKey);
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
