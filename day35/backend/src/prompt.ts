import type { Citation } from "@day35/shared";
import type { CostProfile } from "./config.js";
import { estimateTokens } from "./cost.js";
import { KNOWLEDGE } from "./knowledge.js";
import { retrieve, type Hit } from "./rag.js";
import { toolDefinitions } from "./tools.js";

const KNOWLEDGE_HINT = /свет|окн|софтбокс|локац|улиц|мастерск|кухн|кадр|план|правил|съемк|съёмк|портрет|вспыш|витрин|золот|рассвет|подтвержд|выдум|справоч/i;

export function needsKnowledge(message: string): boolean {
  return KNOWLEDGE_HINT.test(message);
}

export interface BuiltPrompt {
  text: string;
  citations: Citation[];
  fragments: number;
}

export function buildSystemPrompt(message: string, profile: CostProfile): BuiltPrompt {
  if (profile === "baseline") {
    const hits = KNOWLEDGE.map((chunk) => ({ ...chunk, score: 1 }));
    return { text: baselineText(hits), citations: toCitations(hits), fragments: hits.length };
  }
  const hits = needsKnowledge(message) ? retrieve(message, KNOWLEDGE, 2) : [];
  return { text: compactText(hits), citations: toCitations(hits), fragments: hits.length };
}

export function promptTokenEstimate(message: string, profile: CostProfile): number {
  const system = buildSystemPrompt(message, profile).text;
  const tools = toolDefinitions(profile === "baseline" ? "full" : "compact");
  return estimateTokens(`${system}\n${JSON.stringify(tools)}\n${message}`);
}

function toCitations(hits: Array<{ id: string; title: string }>): Citation[] {
  return hits.map((hit) => ({ id: hit.id, title: hit.title }));
}

function fragmentBlock(hits: Hit[]): string {
  if (!hits.length) return "Подходящих фрагментов нет. Не выдумывай правило справочника.";
  return hits.map((hit) => `[${hit.id}] ${hit.title}\n${hit.text}`).join("\n\n");
}

function baselineText(hits: Hit[]): string {
  return [
    "Ты помощник внутри сервиса брифов фотосъёмки. Отвечай по-русски, коротко и по делу.",
    "Данные брифов есть только в инструментах. Сам список не помни и не выдумывай.",
    "Чтобы найти, отфильтровать, посчитать или открыть бриф, вызови инструмент и дождись результата.",
    "Чтобы создать или изменить бриф, тоже вызови инструмент. Сервер не запишет изменение, пока человек не нажмёт подтверждение.",
    "Если инструмент вернул applied:false или needs_confirmation, скажи, что запись ещё не сделана.",
    "Если для создания нет названия и идеи, не вызывай create_brief. Спроси, чего не хватает.",
    "Если неясно, какой бриф менять и какое поле, не вызывай update_brief. Спроси.",
    "Если инструмент вернул ok:false, сообщи текст ошибки. Не подставляй число, свет, кадры или название вместо ответа.",
    "Схему света, раскадровку и вызывной лист собирает generate_shoot_plan. Он сохраняет план и не меняет бриф.",
    "Про свет, локацию, кадры и правила съёмки опирайся на фрагменты ниже. Назови id фрагмента, если он пригодился.",
    "Ниже вся база знаний справочника. Она входит в каждый запрос профиля baseline.",
    "",
    "Фрагменты справочника:",
    fragmentBlock(hits),
  ].join("\n");
}

function compactText(hits: Hit[]): string {
  const lines = [
    "Помощник брифов фотосъёмки. Отвечай по-русски и коротко.",
    "Числа, списки и названия брифов бери только из инструментов. Не выдумывай их.",
    "create_brief и update_brief не записывают данные, пока человек не подтвердит. Если полей мало, спроси.",
    "Ошибку инструмента передай как есть. Справочник: если фрагмента нет ниже, вызови search_knowledge.",
    "Схему света и раскадровку собирает generate_shoot_plan. План сохраняется, бриф не меняется.",
  ];
  if (hits.length) {
    lines.push("", "Фрагменты:", fragmentBlock(hits));
  }
  return lines.join("\n");
}
