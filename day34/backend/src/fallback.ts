import type { AskSuccess, Channel, Citation, ToolTraceItem } from "@day34/shared";
import type { CostProfile } from "./config.js";
import { KNOWLEDGE } from "./knowledge.js";
import { needsKnowledge } from "./prompt.js";
import { retrieve } from "./rag.js";
import type { BriefStore } from "./store.js";

const NOTE = "ИИ-модель сейчас временно недоступна, показываю данные напрямую из сервиса.";

export function localAnswer(message: string, store: BriefStore, profile: CostProfile, reason: string, channel: Channel): AskSuccess {
  const counted = countAnswer(message, store);
  if (counted) return pack(counted.reply, counted.tools, [], profile, reason, channel);
  const listed = listAnswer(message, store);
  if (listed) return pack(listed.reply, listed.tools, [], profile, reason, channel);
  if (needsKnowledge(message)) {
    const hits = retrieve(message, KNOWLEDGE, 2);
    if (hits.length) {
      const reply = `${NOTE} ${hits.map((hit) => `${hit.title}: ${hit.text}`).join(" ")}`;
      const tools: ToolTraceItem[] = [{ name: "search_knowledge", ok: true, summary: hits.map((hit) => hit.id).join(", ") }];
      const citations: Citation[] = hits.map((hit) => ({ id: hit.id, title: hit.title }));
      return pack(reply, tools, citations, profile, reason, channel);
    }
  }
  return pack(
    "ИИ-модель сейчас временно недоступна, поэтому создать или изменить бриф и придумать сценарий я не могу. Повторите запрос позже. Сохранённые брифы по-прежнему открыты в списке справа.",
    [],
    [],
    profile,
    reason,
    channel,
  );
}

function pack(reply: string, tools: ToolTraceItem[], citations: Citation[], profile: CostProfile, reason: string, channel: Channel): AskSuccess {
  return {
    ok: true,
    model: "local",
    reply,
    channel,
    pending: null,
    tools,
    citations,
    cached: false,
    degraded: true,
    degradedReason: reason,
    profile,
  };
}

function countAnswer(message: string, store: BriefStore): { reply: string; tools: ToolTraceItem[] } | null {
  if (!/сколько|посчита|количеств|число бриф/i.test(message)) return null;
  const status = /ready|готов/i.test(message) ? "ready" as const : /draft|чернов/i.test(message) ? "draft" as const : undefined;
  const filters = status ? { status } : {};
  const count = store.count(filters);
  const names = store.filter(filters).map((item) => item.title);
  const title = status ? `Брифов со статусом ${status}` : "Всего брифов";
  const reply = `${NOTE} ${title}: ${count}.${names.length ? ` Названия: ${names.join(", ")}.` : ""}`;
  return { reply, tools: [{ name: "count_briefs", ok: true, summary: `Количество: ${count}` }] };
}

function listAnswer(message: string, store: BriefStore): { reply: string; tools: ToolTraceItem[] } | null {
  if (!/список|какие бриф|покажи бриф|все бриф|как они называ/i.test(message)) return null;
  const briefs = store.list();
  const lines = briefs.map((item) => `${item.title} (${item.status})`).join("; ");
  return {
    reply: `${NOTE} Сохранённые брифы (${briefs.length}): ${lines}.`,
    tools: [{ name: "filter_briefs", ok: true, summary: `В списке ${briefs.length}` }],
  };
}
