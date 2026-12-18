import { fallbackShootPlan, isLightPreset, type Brief, type BriefStatus, type Citation, type LightPreset, type PendingChange, type ShootPlan, type Shot } from "@day35/shared";
import type { KnowledgeChunk } from "./knowledge.js";
import { KNOWLEDGE } from "./knowledge.js";
import type { PendingBook } from "./pending.js";
import { retrieve } from "./rag.js";
import type { BriefDraft, BriefFilters, BriefPatch, BriefStore } from "./store.js";

export const TOOL_NAMES = [
  "find_briefs",
  "filter_briefs",
  "count_briefs",
  "get_brief",
  "search_knowledge",
  "create_brief",
  "update_brief",
  "generate_shoot_plan",
] as const;

export type ToolName = (typeof TOOL_NAMES)[number];

export interface ToolOutcome {
  ok: boolean;
  summary: string;
  body: Record<string, unknown>;
  pending?: PendingChange;
  citations?: Citation[];
}

export interface ToolContext {
  store: BriefStore;
  pending: PendingBook;
  knowledge?: KnowledgeChunk[];
  allowStage: boolean;
  secret?: string;
  generatePlan?: (brief: Brief, preset: LightPreset) => Promise<ShootPlan>;
}

const COMPACT_TOOL: Record<string, string> = {
  find_briefs: "Поиск брифов по тексту. Только чтение.",
  filter_briefs: "Фильтр брифов. Только чтение.",
  count_briefs: "Сколько брифов. Только чтение.",
  get_brief: "Один бриф по id. Только чтение.",
  search_knowledge: "Фрагмент справочника: свет, локация, кадры, правила.",
  create_brief: "Подготовить новый бриф. Запись только после подтверждения.",
  update_brief: "Подготовить правку брифа. Запись только после подтверждения.",
  generate_shoot_plan: "Схема света, раскадровка и вызывной лист. Сохраняет план, бриф не меняет.",
};

export function toolDefinitions(style: "full" | "compact" = "full"): unknown[] {
  const full = [
    fn("find_briefs", "Найти брифы по тексту в названии, идее, настроении, свете или локации. Ничего не меняет.", {
      query: { type: "string", description: "Текст поиска" },
    }, ["query"]),
    fn("filter_briefs", "Отфильтровать брифы по статусу, настроению, локации и числу людей. Ничего не меняет.", filtersSchema(), []),
    fn("count_briefs", "Посчитать брифы. Те же фильтры, что у filter_briefs. Без фильтров считает все. Ничего не меняет.", filtersSchema(), []),
    fn("get_brief", "Открыть один бриф по id. Если id нет, вернёт ошибку. Ничего не меняет.", {
      id: { type: "string", description: "Идентификатор брифа" },
    }, ["id"]),
    fn("search_knowledge", "Найти фрагменты справочника про свет, локации, типы кадров и правила съёмки.", {
      query: { type: "string", description: "О чём искать в справочнике" },
    }, ["query"]),
    fn(
      "create_brief",
      "Подготовить новый бриф. Запись не выполняется: человек должен подтвердить. Нужны название и идея. Если их нет, инструмент не вызывай, спроси человека.",
      {
        title: { type: "string" },
        idea: { type: "string" },
        mood: { type: "string" },
        people: { type: "integer" },
        lighting: { type: "string" },
        location: { type: "string" },
        status: { type: "string", enum: ["draft", "ready"] },
        shots: { type: "array", items: { type: "object", properties: { title: { type: "string" }, framing: { type: "string" } }, required: ["title", "framing"] } },
      },
      ["title", "idea"],
    ),
    fn(
      "update_brief",
      "Подготовить изменение существующего брифа. Запись не выполняется, пока человек не подтвердит. Нужны id и хотя бы одно поле.",
      {
        id: { type: "string" },
        title: { type: "string" },
        idea: { type: "string" },
        mood: { type: "string" },
        people: { type: "integer" },
        lighting: { type: "string" },
        location: { type: "string" },
        status: { type: "string", enum: ["draft", "ready"] },
        shots: { type: "array", items: { type: "object", properties: { title: { type: "string" }, framing: { type: "string" } }, required: ["title", "framing"] } },
      },
      ["id"],
    ),
    fn(
      "generate_shoot_plan",
      "Собрать и сохранить режиссёрский план: схема света, раскадровка, тайминг и вызывной лист. Бриф не меняет. Нужен id или название.",
      {
        id: { type: "string", description: "Идентификатор брифа" },
        title: { type: "string", description: "Название брифа, если id неизвестен" },
        preset: { type: "string", enum: ["original", "golden_hour", "cool_daylight", "dramatic_studio"] },
      },
      [],
    ),
  ];
  return style === "compact" ? slimTools(full) : full;
}

function slimTools(full: unknown[]): unknown[] {
  return full.map((item) => {
    const record = item as { function: { name: string; description: string; parameters: { properties: Record<string, Record<string, unknown>>; required: string[] } } };
    const properties: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(record.function.parameters.properties)) {
      const slim: Record<string, unknown> = {};
      if (typeof value.type === "string") slim.type = value.type;
      if (value.enum) slim.enum = value.enum;
      if (value.items) slim.items = { type: "object" };
      properties[key] = slim;
    }
    return {
      type: "function",
      function: {
        name: record.function.name,
        description: COMPACT_TOOL[record.function.name] || record.function.description,
        parameters: { type: "object", properties, required: record.function.parameters.required },
      },
    };
  });
}

export async function executeTool(name: string, args: unknown, ctx: ToolContext): Promise<ToolOutcome> {
  const cleanArgs = scrubValue(args, ctx.secret ?? "");
  try {
    const outcome = await dispatch(name, cleanArgs, ctx);
    return scrubValue(outcome, ctx.secret ?? "");
  } catch (error) {
    const message = error instanceof Error ? error.message : "неизвестная ошибка";
    const summary = scrubText(`Инструмент ${name} отказал: ${message}`, ctx.secret ?? "");
    return fail(summary);
  }
}

async function dispatch(name: string, args: unknown, ctx: ToolContext): Promise<ToolOutcome> {
  const body = asObject(args);
  if (!body) return fail("Аргументы инструмента должны быть объектом");
  if (name === "find_briefs") return findBriefs(body, ctx);
  if (name === "filter_briefs") return filterBriefs(body, ctx);
  if (name === "count_briefs") return countBriefs(body, ctx);
  if (name === "get_brief") return getBrief(body, ctx);
  if (name === "search_knowledge") return searchKnowledge(body, ctx);
  if (name === "create_brief") return createBrief(body, ctx);
  if (name === "update_brief") return updateBrief(body, ctx);
  if (name === "generate_shoot_plan") return generateShootPlan(body, ctx);
  return fail(`Инструмента ${name} нет`);
}

async function generateShootPlan(body: Record<string, unknown>, ctx: ToolContext): Promise<ToolOutcome> {
  if (body.preset !== undefined && !isLightPreset(body.preset)) {
    return fail("Пресет должен быть original, golden_hour, cool_daylight или dramatic_studio. План не собран.");
  }
  const preset: LightPreset = isLightPreset(body.preset) ? body.preset : "original";
  const found = resolveBrief(body, ctx);
  if (!found.ok) return fail(found.error);
  const plan = ctx.generatePlan
    ? await ctx.generatePlan(found.brief, preset)
    : ctx.store.savePlan(found.brief.id, fallbackShootPlan(found.brief, preset));
  const lights = plan.lightingSetup.sources.map((source) => `${source.label} ${source.kelvin}K`).join(", ");
  const mode = plan.degraded ? " Резервный режим, без модели." : " Собрала модель.";
  return ok(
    `Режиссёрский план «${found.brief.title}» сохранён. Кадров: ${plan.storyboard.length}. Свет: ${lights}.${mode}`,
    { briefId: found.brief.id, preset, degraded: plan.degraded, plan },
  );
}

function resolveBrief(body: Record<string, unknown>, ctx: ToolContext): { ok: true; brief: Brief } | { ok: false; error: string } {
  if (body.id !== undefined) {
    const id = readString(body.id, 80);
    if (!id) return { ok: false, error: "id брифа пустой. План не собран." };
    const brief = ctx.store.get(id);
    if (!brief) return { ok: false, error: `Бриф ${id} не найден. План не собран.` };
    return { ok: true, brief };
  }
  const rawTitle = body.title !== undefined ? body.title : body.query;
  if (rawTitle === undefined) return { ok: false, error: "Нужен id или название брифа. План не собран." };
  const title = readString(rawTitle, 200);
  if (!title) return { ok: false, error: "Название брифа пустое. План не собран." };
  const hits = ctx.store.find(title);
  const exact = hits.filter((item) => normTitle(item.title) === normTitle(title));
  const chosen = exact[0] ?? (hits.length === 1 ? hits[0] : undefined);
  if (!chosen) {
    if (hits.length > 1) {
      return { ok: false, error: `Найдено несколько брифов (${hits.map((item) => item.title).join(", ")}). Уточните id. План не собран.` };
    }
    return { ok: false, error: `Бриф «${title}» не найден. План не собран.` };
  }
  return { ok: true, brief: chosen };
}

function normTitle(value: string): string {
  return value.toLowerCase().replace(/ё/g, "е").trim();
}

function findBriefs(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  const query = readString(body.query, 200);
  if (!query) return fail("Для поиска нужен непустой query");
  const briefs = ctx.store.find(query).map(publicBrief);
  const summary = briefs.length
    ? `Найдено ${briefs.length}: ${briefs.map((item) => item.title).join(", ")}`
    : "Ничего не найдено";
  return ok(summary, { briefs });
}

function filterBriefs(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  const filters = readFilters(body);
  if (!filters.ok) return fail(filters.error);
  const briefs = ctx.store.filter(filters.value).map(publicBrief);
  const summary = briefs.length
    ? `Фильтр нашёл ${briefs.length}: ${briefs.map((item) => item.title).join(", ")}`
    : "Фильтр ничего не нашёл";
  return ok(summary, { briefs });
}

function countBriefs(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  const filters = readFilters(body);
  if (!filters.ok) return fail(filters.error);
  const count = ctx.store.count(filters.value);
  return ok(`Количество: ${count}`, { count });
}

function getBrief(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  const id = readString(body.id, 80);
  if (!id) return fail("Нужен id брифа");
  const brief = ctx.store.get(id);
  if (!brief) return fail(`Бриф ${id} не найден`);
  return ok(`Открыт бриф «${brief.title}»`, { brief: publicBrief(brief) });
}

function searchKnowledge(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  const query = readString(body.query, 300);
  if (!query) return fail("Для справочника нужен query");
  const hits = retrieve(query, ctx.knowledge ?? KNOWLEDGE, 3);
  const citations = hits.map((hit) => ({ id: hit.id, title: hit.title }));
  const summary = hits.length ? `Фрагменты: ${hits.map((hit) => hit.id).join(", ")}` : "В справочнике нет подходящего фрагмента";
  return {
    ok: true,
    summary,
    citations,
    body: {
      ok: true,
      summary,
      fragments: hits.map((hit) => ({ id: hit.id, title: hit.title, text: hit.text })),
    },
  };
}

function createBrief(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  if (!ctx.allowStage) return fail("Уже есть изменение, которое ждёт подтверждения. Второе не создаю.");
  const draft = readDraft(body);
  if (!draft.ok) return fail(draft.error);
  const pending = ctx.pending.stageCreate(draft.value);
  return {
    ok: true,
    summary: pending.summary,
    pending,
    body: {
      ok: true,
      applied: false,
      needs_confirmation: true,
      summary: pending.summary,
      actionId: pending.actionId,
      preview: pending.preview,
    },
  };
}

function updateBrief(body: Record<string, unknown>, ctx: ToolContext): ToolOutcome {
  if (!ctx.allowStage) return fail("Уже есть изменение, которое ждёт подтверждения. Второе не создаю.");
  const id = readString(body.id, 80);
  if (!id) return fail("Не указан id брифа. Уточните, какой бриф менять. Изменение не подготовлено.");
  const current = ctx.store.get(id);
  if (!current) return fail(`Бриф ${id} не найден. Изменение не подготовлено.`);
  const patch = readPatch(body);
  if (!patch.ok) return fail(patch.error);
  const pending = ctx.pending.stageUpdate(id, patch.value, current);
  return {
    ok: true,
    summary: pending.summary,
    pending,
    body: {
      ok: true,
      applied: false,
      needs_confirmation: true,
      summary: pending.summary,
      actionId: pending.actionId,
      preview: pending.preview,
    },
  };
}

function readDraft(body: Record<string, unknown>): { ok: true; value: BriefDraft } | { ok: false; error: string } {
  const title = readString(body.title, 160);
  const idea = readString(body.idea, 2000);
  if (!title && !idea) return { ok: false, error: "Не хватает названия и идеи. Спросите их у человека, бриф не создан." };
  if (!title) return { ok: false, error: "Не хватает названия брифа. Спросите его у человека, бриф не создан." };
  if (!idea) return { ok: false, error: "Не хватает идеи съёмки. Спросите её у человека, бриф не создан." };
  const draft: BriefDraft = { title, idea };
  const mood = optionalString(body.mood, 200);
  if (!mood.ok) return { ok: false, error: "Настроение должно быть короткой непустой строкой" };
  if (mood.value !== undefined) draft.mood = mood.value;
  if (body.people !== undefined) {
    const people = readPeople(body.people);
    if (people === null) return { ok: false, error: "Число людей должно быть целым от 0 до 30" };
    draft.people = people;
  }
  const lighting = optionalString(body.lighting, 2000);
  if (!lighting.ok) return { ok: false, error: "Свет должен быть непустой строкой" };
  if (lighting.value !== undefined) draft.lighting = lighting.value;
  const location = optionalString(body.location, 2000);
  if (!location.ok) return { ok: false, error: "Локация должна быть непустой строкой" };
  if (location.value !== undefined) draft.location = location.value;
  if (body.status !== undefined) {
    const status = readStatus(body.status);
    if (!status) return { ok: false, error: "Статус должен быть draft или ready" };
    draft.status = status;
  }
  if (body.shots !== undefined) {
    const shots = readShots(body.shots);
    if (!shots) return { ok: false, error: "Кадры: от 1 до 6 объектов с title и framing" };
    draft.shots = shots;
  }
  return { ok: true, value: draft };
}

function readPatch(body: Record<string, unknown>): { ok: true; value: BriefPatch } | { ok: false; error: string } {
  const patch: BriefPatch = {};
  if (body.title !== undefined) {
    const title = readString(body.title, 160);
    if (!title) return { ok: false, error: "Название должно быть непустой строкой" };
    patch.title = title;
  }
  if (body.idea !== undefined) {
    const idea = readString(body.idea, 2000);
    if (!idea) return { ok: false, error: "Идея должна быть непустой строкой" };
    patch.idea = idea;
  }
  if (body.mood !== undefined) {
    const mood = readString(body.mood, 200);
    if (!mood) return { ok: false, error: "Настроение должно быть непустой строкой" };
    patch.mood = mood;
  }
  if (body.people !== undefined) {
    const people = readPeople(body.people);
    if (people === null) return { ok: false, error: "Число людей должно быть целым от 0 до 30" };
    patch.people = people;
  }
  if (body.lighting !== undefined) {
    const lighting = readString(body.lighting, 2000);
    if (!lighting) return { ok: false, error: "Свет должен быть непустой строкой" };
    patch.lighting = lighting;
  }
  if (body.location !== undefined) {
    const location = readString(body.location, 2000);
    if (!location) return { ok: false, error: "Локация должна быть непустой строкой" };
    patch.location = location;
  }
  if (body.status !== undefined) {
    const status = readStatus(body.status);
    if (!status) return { ok: false, error: "Статус должен быть draft или ready" };
    patch.status = status;
  }
  if (body.shots !== undefined) {
    const shots = readShots(body.shots);
    if (!shots) return { ok: false, error: "Кадры: от 1 до 6 объектов с title и framing" };
    patch.shots = shots;
  }
  if (!Object.keys(patch).length) {
    return { ok: false, error: "Не указано, что изменить. Уточните поле. Изменение не подготовлено." };
  }
  return { ok: true, value: patch };
}

function readFilters(body: Record<string, unknown>): { ok: true; value: BriefFilters } | { ok: false; error: string } {
  const filters: BriefFilters = {};
  if (body.status !== undefined) {
    const status = readStatus(body.status);
    if (!status) return { ok: false, error: "Статус фильтра должен быть draft или ready" };
    filters.status = status;
  }
  if (body.mood !== undefined) {
    const mood = readString(body.mood, 200);
    if (!mood) return { ok: false, error: "Фильтр настроения должен быть непустой строкой" };
    filters.mood = mood;
  }
  if (body.location !== undefined) {
    const location = readString(body.location, 200);
    if (!location) return { ok: false, error: "Фильтр локации должен быть непустой строкой" };
    filters.location = location;
  }
  if (body.peopleMin !== undefined) {
    const people = readPeople(body.peopleMin);
    if (people === null) return { ok: false, error: "peopleMin должен быть целым от 0 до 30" };
    filters.peopleMin = people;
  }
  if (body.peopleMax !== undefined) {
    const people = readPeople(body.peopleMax);
    if (people === null) return { ok: false, error: "peopleMax должен быть целым от 0 до 30" };
    filters.peopleMax = people;
  }
  return { ok: true, value: filters };
}

function publicBrief(brief: { id: string; title: string; idea: string; mood: string; people: number; lighting: string; location: string; status: BriefStatus; shots: Shot[] }) {
  return {
    id: brief.id,
    title: brief.title,
    idea: brief.idea,
    mood: brief.mood,
    people: brief.people,
    lighting: brief.lighting,
    location: brief.location,
    status: brief.status,
    shots: brief.shots,
  };
}

function ok(summary: string, data: Record<string, unknown>): ToolOutcome {
  return { ok: true, summary, body: { ok: true, summary, ...data } };
}

function fail(summary: string): ToolOutcome {
  return { ok: false, summary, body: { ok: false, error: summary } };
}

function fn(name: string, description: string, properties: Record<string, unknown>, required: string[]): unknown {
  return {
    type: "function",
    function: {
      name,
      description,
      parameters: { type: "object", properties, required },
    },
  };
}

function filtersSchema(): Record<string, unknown> {
  return {
    status: { type: "string", enum: ["draft", "ready"] },
    mood: { type: "string" },
    location: { type: "string" },
    peopleMin: { type: "integer" },
    peopleMax: { type: "integer" },
  };
}

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function readString(value: unknown, max: number): string | null {
  if (typeof value !== "string") return null;
  const text = value.trim();
  if (!text || text.length > max) return null;
  return text;
}

function optionalString(value: unknown, max: number): { ok: true; value?: string } | { ok: false } {
  if (value === undefined) return { ok: true };
  const text = readString(value, max);
  if (!text) return { ok: false };
  return { ok: true, value: text };
}

function readPeople(value: unknown): number | null {
  if (typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 30) return value;
  if (typeof value === "string" && /^\d+$/.test(value.trim())) {
    const parsed = Number(value.trim());
    if (parsed <= 30) return parsed;
  }
  return null;
}

function readStatus(value: unknown): BriefStatus | null {
  if (value === "draft" || value === "ready") return value;
  return null;
}

function readShots(value: unknown): Shot[] | null {
  if (!Array.isArray(value) || value.length < 1 || value.length > 6) return null;
  const shots: Shot[] = [];
  for (const item of value) {
    const row = asObject(item);
    if (!row) return null;
    const title = readString(row.title, 160);
    const framing = readString(row.framing, 400);
    if (!title || !framing) return null;
    shots.push({ title, framing });
  }
  return shots;
}

export function scrubText(text: string, secret: string): string {
  if (!secret || !text) return text || "";
  return text.split(secret).join("[ключ скрыт]");
}

function scrubValue<T>(value: T, secret: string): T {
  if (!secret) return value;
  const json = JSON.stringify(value);
  if (!json || !json.includes(secret)) return value;
  return JSON.parse(scrubText(json, secret)) as T;
}
