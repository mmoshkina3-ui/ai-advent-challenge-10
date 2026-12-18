import { fallbackShootPlan, type AskSuccess, type Channel, type Citation, type LightPreset, type ToolTraceItem } from "@day35/shared";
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
  const planned = planAnswer(message, store);
  if (planned) return pack(planned.reply, planned.tools, [], profile, reason, channel);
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

function planAnswer(message: string, store: BriefStore): { reply: string; tools: ToolTraceItem[] } | null {
  if (!/режисс|схем[аеуы]\s+свет|раскадров|вызывн|план съ[её]м/i.test(message)) return null;
  const briefs = store.list();
  const needle = message.toLowerCase().replace(/ё/g, "е");
  const exact = briefs.find((item) => needle.includes(item.title.toLowerCase().replace(/ё/g, "е")));
  const loose = briefs.filter((item) => item.title.toLowerCase().replace(/ё/g, "е").split(/\s+/).some((word) => word.length > 4 && needle.includes(word)));
  const brief = exact ?? (loose.length === 1 ? loose[0] : undefined);
  if (!brief) {
    return {
      reply: `${NOTE} Назовите бриф, для которого собрать схему света. Сейчас в списке: ${briefs.map((item) => item.title).join(", ")}.`,
      tools: [{ name: "generate_shoot_plan", ok: false, summary: "Бриф не выбран" }],
    };
  }
  const preset = presetFromMessage(message);
  const plan = store.savePlan(brief.id, fallbackShootPlan(brief, preset));
  const lights = plan.lightingSetup.sources.map((source) => `${source.label} ${source.kelvin}K`).join(", ");
  return {
    reply: `${NOTE} Режиссёрский план для «${brief.title}» собран без модели и сохранён. Свет: ${lights}. Кадров: ${plan.storyboard.length}. Откройте вкладку «Режиссёрский план» или кнопку «План и свет».`,
    tools: [{ name: "generate_shoot_plan", ok: true, summary: `План ${brief.id}, пресет ${preset}, резервный режим` }],
  };
}

function presetFromMessage(message: string): LightPreset {
  const text = message.toLowerCase().replace(/ё/g, "е");
  if (/золот/.test(text)) return "golden_hour";
  if (/холодн/.test(text)) return "cool_daylight";
  if (/контрастн|студийн/.test(text)) return "dramatic_studio";
  return "original";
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
