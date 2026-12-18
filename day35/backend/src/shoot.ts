import { randomUUID } from "node:crypto";
import type { Brief, FramingKind, LightPreset, LightRole, ShootPlan, StoryboardShot } from "@day35/shared";
import { buildTimeline, fallbackShootPlan, parseShootPlan } from "@day35/shared";
import type { AppConfig } from "./config.js";
import { costUsd } from "./cost.js";
import { completeChat, UpstreamError, type ChatAttempt } from "./deepseek.js";
import { wrapFetch, type FaultControl } from "./fault.js";
import type { Hub } from "./hub.js";
import type { LlmCallRecord, Monitor } from "./metrics.js";
import { QueueRejected } from "./queue.js";
import type { BriefStore } from "./store.js";
import { scrubText } from "./tools.js";

const LENS: Record<FramingKind, number> = { closeup: 85, medium: 50, wide: 35, detail: 90 };
const ANGLES: Record<FramingKind, string> = {
  closeup: "чуть выше глаз",
  medium: "уровень глаз",
  wide: "уровень глаз, шаг назад",
  detail: "почти сверху, не плоский каталог",
};

export interface PlanResult {
  plan: ShootPlan;
  cached: boolean;
  source: "cache" | "model" | "fallback";
}

interface ModelDraft {
  note: string;
  tips: Partial<Record<LightRole, { label?: string; tip?: string }>>;
  storyboard: Array<Omit<StoryboardShot, "id" | "order" | "done">>;
  checklist: string[];
  backupPlan: string;
  vkPromoCaption: string;
}

export class ShootPlanService {
  hits = 0;
  misses = 0;
  modelGenerations = 0;
  fallbackGenerations = 0;
  private readonly cache = new Map<string, { plan: ShootPlan; expires: number }>();

  constructor(private readonly deps: {
    store: BriefStore;
    config: AppConfig;
    fetchImpl?: typeof fetch;
    fault?: FaultControl;
    hub?: Hub;
    monitor?: Monitor;
    now?: () => Date;
  }) {}

  async generate(brief: Brief, preset: LightPreset, refresh = false, skipQueue = false): Promise<PlanResult> {
    const key = cacheKey(brief, preset);
    const nowMs = this.deps.now?.().getTime() ?? Date.now();
    if (!refresh) {
      const hit = this.cache.get(key);
      if (hit && hit.expires > nowMs) {
        this.hits += 1;
        const plan = preserveDone(hit.plan, this.deps.store.getPlan(brief.id));
        this.deps.store.savePlan(brief.id, plan);
        return { plan, cached: true, source: "cache" };
      }
    }
    this.misses += 1;
    const started = Date.now();
    const blocked = this.blockReason();
    let plan: ShootPlan;
    let source: "model" | "fallback" = "fallback";
    let attempts: ChatAttempt[] = [];
    if (!blocked) {
      try {
        const first = await this.draftFromModel(brief, preset, skipQueue);
        attempts = first.attempts;
        if (first.plan) {
          plan = first.plan;
          source = "model";
        } else {
          try {
            const second = await this.draftFromModel(brief, preset, skipQueue);
            attempts = attempts.concat(second.attempts);
            if (second.plan) {
              plan = second.plan;
              source = "model";
            } else {
              plan = this.fallback(brief, preset, "Ответ модели не прошёл схему плана");
            }
          } catch (error) {
            if (error instanceof UpstreamError) attempts = attempts.concat(error.attempts);
            plan = this.fallback(brief, preset, reasonOf(error));
          }
        }
      } catch (error) {
        if (error instanceof UpstreamError) attempts = error.attempts;
        plan = this.fallback(brief, preset, reasonOf(error));
      }
    } else {
      plan = this.fallback(brief, preset, blocked);
    }
    plan = preserveDone(plan, this.deps.store.getPlan(brief.id));
    const checked = parseShootPlan(plan) ?? this.fallback(brief, preset, "План не собрался");
    this.deps.store.savePlan(brief.id, checked);
    this.remember(key, checked, nowMs);
    if (source === "model") this.modelGenerations += 1;
    else this.fallbackGenerations += 1;
    if (source === "fallback") this.deps.hub?.stats && (this.deps.hub.stats.degraded += 1);
    this.record(brief, preset, source, checked, attempts, Date.now() - started);
    return { plan: checked, cached: false, source };
  }

  renderMetrics(): string {
    return [
      "# HELP day35_shoot_plan_cache_hits_total Попадания в кэш режиссёрского плана",
      "# TYPE day35_shoot_plan_cache_hits_total counter",
      `day35_shoot_plan_cache_hits_total ${this.hits}`,
      "# HELP day35_shoot_plan_cache_misses_total Промахи кэша режиссёрского плана",
      "# TYPE day35_shoot_plan_cache_misses_total counter",
      `day35_shoot_plan_cache_misses_total ${this.misses}`,
      "# HELP day35_shoot_plan_generations_total Сборки режиссёрского плана",
      "# TYPE day35_shoot_plan_generations_total counter",
      `day35_shoot_plan_generations_total{source="model"} ${this.modelGenerations}`,
      `day35_shoot_plan_generations_total{source="fallback"} ${this.fallbackGenerations}`,
    ].join("\n");
  }

  private fallback(brief: Brief, preset: LightPreset, reason: string): ShootPlan {
    const clean = scrubText(reason, this.deps.config.apiKey).slice(0, 280) || "Модель недоступна";
    return fallbackShootPlan(brief, preset, clean, this.deps.now?.() ?? new Date());
  }

  private blockReason(): string | null {
    if (!this.deps.config.apiKey) return "На сервере не задан ключ модели";
    if (this.deps.fault?.mode === "llm_down") return "Модель отключена режимом llm_down";
    if (this.deps.hub?.breaker.isOpen()) return "Модель недавно отвечала ошибкой, circuit breaker открыт";
    const budget = this.deps.monitor?.currentBudget().daily;
    if (budget !== undefined && this.deps.monitor && this.deps.monitor.spendToday() >= budget) {
      return "Дневной бюджет сервиса исчерпан";
    }
    return null;
  }

  private async draftFromModel(brief: Brief, preset: LightPreset, skipQueue: boolean): Promise<{ plan: ShootPlan | null; attempts: ChatAttempt[] }> {
    const turn = await this.askModel(brief, preset, skipQueue);
    const draft = readModelDraft(turn.content);
    const built = draft ? finishFromModel(brief, preset, draft, this.deps.now?.() ?? new Date()) : null;
    const parsed = built ? parseShootPlan(built) : null;
    return { plan: parsed, attempts: turn.attempts };
  }

  private askModel(brief: Brief, preset: LightPreset, skipQueue: boolean): Promise<Awaited<ReturnType<typeof completeChat>>> {
    const run = () => completeChat({
      apiKey: this.deps.config.apiKey,
      model: this.deps.config.modelPrimary,
      url: this.deps.config.apiUrl,
      messages: [
        { role: "system", content: "Ты режиссёр съёмки. Верни один JSON-объект без markdown. Не выдумывай другую локацию и других людей." },
        { role: "user", content: modelPrompt(brief, preset) },
      ],
      tools: [],
      jsonObject: true,
      temperature: 0.2,
      maxTokens: Math.max(this.deps.config.maxTokens, 1600),
      timeoutMs: this.deps.config.timeoutMs,
      maxRetries: this.deps.config.maxRetries,
      retryDelayMs: this.deps.config.retryDelayMs,
      fetchImpl: wrapFetch(this.deps.fetchImpl ?? fetch, this.deps.fault),
    });
    if (!this.deps.hub || skipQueue) return run();
    return this.deps.hub.queue.run(run).then((item) => item.value);
  }

  private remember(key: string, plan: ShootPlan, nowMs: number): void {
    if (this.cache.has(key)) this.cache.delete(key);
    this.cache.set(key, { plan: structuredClone(plan), expires: nowMs + this.deps.config.cacheTtlMs });
    while (this.cache.size > this.deps.config.cacheMaxEntries) {
      const oldest = this.cache.keys().next().value;
      if (oldest === undefined) break;
      this.cache.delete(oldest);
    }
  }

  private record(brief: Brief, preset: LightPreset, source: "model" | "fallback", plan: ShootPlan, attempts: ChatAttempt[], durationMs: number): void {
    if (!this.deps.monitor) return;
    const pricing = this.deps.config.primaryPricing;
    const llmCalls: LlmCallRecord[] = attempts.map((attempt) => ({
      durationMs: attempt.durationMs,
      httpStatus: attempt.httpStatus,
      status: attempt.status,
      errorType: attempt.errorType,
      usage: attempt.usage,
      costUsd: costUsd(pricing, attempt.usage),
    }));
    const promptTokens = llmCalls.reduce((sum, call) => sum + call.usage.promptTokens, 0);
    const completionTokens = llmCalls.reduce((sum, call) => sum + call.usage.completionTokens, 0);
    const totalTokens = llmCalls.reduce((sum, call) => sum + call.usage.totalTokens, 0);
    this.deps.monitor.record({
      id: randomUUID(),
      ts: new Date().toISOString(),
      channel: "shoot-plan",
      message: scrubText(`план ${brief.id} ${preset}`, this.deps.config.apiKey).slice(0, 180),
      durationMs,
      status: "ok",
      errorType: null,
      errorMessage: source === "fallback" ? plan.degradedReason?.slice(0, 400) ?? null : null,
      code: source === "fallback" ? "degraded" : null,
      retries: Math.max(0, attempts.length - 1),
      llmCalls,
      tools: [{ name: "generate_shoot_plan", status: "ok" }],
      costUsd: llmCalls.reduce((sum, call) => sum + call.costUsd, 0),
      promptTokens,
      completionTokens,
      totalTokens,
      estimated: llmCalls.some((call) => call.usage.estimated),
      faultMode: this.deps.fault?.mode ?? "none",
    });
  }
}

export function readModelDraft(raw: string): ModelDraft | null {
  const json = extractJson(raw);
  const body = asObject(json);
  if (!body) return null;
  const camera = asObject(body.camera);
  const note = camera && typeof camera.note === "string" ? camera.note.trim() : "";
  if (note.length > 280) return null;
  const lighting = asObject(body.lightingSetup);
  if (!lighting || !Array.isArray(lighting.sources)) return null;
  const tips: ModelDraft["tips"] = {};
  for (const item of lighting.sources) {
    const source = asObject(item);
    if (!source || !isRole(source.role)) return null;
    const tip = optionalText(source.tip, 220);
    const label = optionalText(source.label, 40);
    if (tip === null || label === null) return null;
    tips[source.role] = { tip: tip || undefined, label: label || undefined };
  }
  if (!Array.isArray(body.storyboard) || body.storyboard.length < 1 || body.storyboard.length > 6) return null;
  const storyboard: ModelDraft["storyboard"] = [];
  for (const item of body.storyboard) {
    const shot = asObject(item);
    if (!shot) return null;
    const title = requiredText(shot.title, 1, 80);
    const poseCue = requiredText(shot.poseCue, 1, 180);
    const lightingNote = requiredText(shot.lightingNote, 1, 180);
    const angle = requiredText(shot.angle, 1, 180) || ANGLES[shot.framing as FramingKind];
    if (!title || !poseCue || !lightingNote || !isFraming(shot.framing)) return null;
    const lensMm = typeof shot.lensMm === "number" && Number.isInteger(shot.lensMm) && shot.lensMm >= 14 && shot.lensMm <= 200
      ? shot.lensMm
      : LENS[shot.framing];
    const durationMin = typeof shot.durationMin === "number" && Number.isInteger(shot.durationMin) && shot.durationMin >= 1 && shot.durationMin <= 40
      ? shot.durationMin
      : null;
    if (durationMin === null || !angle) return null;
    storyboard.push({ title, framing: shot.framing, lensMm, angle, poseCue, lightingNote, durationMin });
  }
  const sheet = asObject(body.callSheet);
  if (!sheet || !Array.isArray(sheet.checklist)) return null;
  const checklist: string[] = [];
  for (const item of sheet.checklist) {
    const line = requiredText(item, 2, 120);
    if (!line) return null;
    checklist.push(line);
  }
  if (checklist.length < 2 || checklist.length > 10) return null;
  const backupPlan = requiredText(sheet.backupPlan, 10, 600) || "";
  const vkPromoCaption = requiredText(sheet.vkPromoCaption, 20, 600) || "";
  if (!backupPlan || !vkPromoCaption) return null;
  return { note, tips, storyboard, checklist, backupPlan, vkPromoCaption };
}

function finishFromModel(brief: Brief, preset: LightPreset, draft: ModelDraft, now: Date): ShootPlan {
  const base = fallbackShootPlan(brief, preset, "Модель недоступна", now);
  const sources = base.lightingSetup.sources.map((source) => {
    const extra = draft.tips[source.role];
    return {
      ...source,
      label: extra?.label || source.label,
      tip: extra?.tip || source.tip,
    };
  });
  const storyboard: StoryboardShot[] = draft.storyboard.map((shot, index) => ({
    ...shot,
    id: `shot-${index + 1}`,
    order: index + 1,
    done: false,
  }));
  return {
    ...base,
    degraded: false,
    degradedReason: undefined,
    camera: { ...base.camera, note: draft.note.length >= 8 ? draft.note : base.camera.note },
    lightingSetup: { ...base.lightingSetup, sources },
    storyboard,
    timeline: buildTimeline(storyboard),
    callSheet: {
      checklist: draft.checklist,
      backupPlan: draft.backupPlan,
      vkPromoCaption: draft.vkPromoCaption,
    },
  };
}

function preserveDone(plan: ShootPlan, previous?: ShootPlan): ShootPlan {
  if (!previous) return plan;
  const byId = new Map(previous.storyboard.map((shot) => [shot.id, shot.done]));
  const byTitle = new Map(previous.storyboard.map((shot) => [norm(shot.title), shot.done]));
  const storyboard = plan.storyboard.map((shot) => ({
    ...shot,
    done: byId.get(shot.id) ?? byTitle.get(norm(shot.title)) ?? false,
  }));
  return { ...plan, storyboard, timeline: buildTimeline(storyboard) };
}

function cacheKey(brief: Brief, preset: LightPreset): string {
  return [
    brief.id,
    preset,
    brief.title,
    brief.idea,
    brief.mood,
    String(brief.people),
    brief.lighting,
    brief.location,
    brief.shots.map((shot) => `${shot.title}|${shot.framing}`).join(";"),
  ].join("\n");
}

function modelPrompt(brief: Brief, preset: LightPreset): string {
  return [
    "Собери режиссёрский план. Поля JSON: camera, lightingSetup, storyboard, callSheet.",
    "camera.note: короткая строка на русском.",
    "lightingSetup.sources: 2..5 источников. role только key, fill, rim, window, practical.",
    "У источника нужен tip на русском. Координаты x,y сервер поставит сам по пресету.",
    "storyboard: 3..6 кадров. framing: closeup, medium, wide или detail.",
    "У кадра обязательны title, framing, lensMm, angle, poseCue, lightingNote, durationMin.",
    "Опирайся на кадры брифа. Не меняй локацию и число людей.",
    `Пресет: ${preset}. ${presetHint(preset)}`,
    "callSheet.checklist: 4..8 коротких строк. backupPlan и vkPromoCaption: тёплый текст на русском.",
    `Бриф: ${JSON.stringify({
      title: brief.title,
      idea: brief.idea,
      mood: brief.mood,
      people: brief.people,
      lighting: brief.lighting,
      location: brief.location,
      shots: brief.shots,
    })}`,
  ].join("\n");
}

function presetHint(preset: LightPreset): string {
  if (preset === "golden_hour") return "Тёплый низкий свет, около 3400K, золотой отражатель.";
  if (preset === "cool_daylight") return "Холодный дневной свет, около 6400K, большой источник как небо.";
  if (preset === "dramatic_studio") return "Жёсткий рисующий, слабый заполняющий, узкий контровой.";
  return "Свет как в брифе, без смены атмосферы.";
}

function extractJson(raw: string): unknown {
  const trimmed = raw.trim();
  const fenced = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/);
  const body = fenced?.[1] ?? trimmed;
  const start = body.indexOf("{");
  const end = body.lastIndexOf("}");
  if (start < 0 || end <= start) return null;
  const slice = body.slice(start, end + 1);
  try {
    return JSON.parse(slice);
  } catch {
    const repaired = balanceJson(repairStoryboardBrace(slice));
    try {
      return JSON.parse(repaired);
    } catch {
      return null;
    }
  }
}

// deepseek-flash иногда закрывает объект лишней } сразу после storyboard, перед callSheet.
function repairStoryboardBrace(input: string): string {
  return input
    .replace(/\]\s*,\s*\}\s*,?\s*(?="callSheet"\s*:)/g, "], ")
    .replace(/\]\s*\}\s*,?\s*(?="callSheet"\s*:)/g, "], ");
}

function balanceJson(input: string): string {
  let out = "";
  let braces = 0;
  let brackets = 0;
  let inString = false;
  let escape = false;
  for (const ch of input) {
    if (inString) {
      out += ch;
      if (escape) {
        escape = false;
        continue;
      }
      if (ch === "\\") {
        escape = true;
        continue;
      }
      if (ch === "\"") inString = false;
      continue;
    }
    if (ch === "\"") {
      inString = true;
      out += ch;
      continue;
    }
    if (ch === "{") {
      braces += 1;
      out += ch;
      continue;
    }
    if (ch === "}") {
      if (braces === 0) continue;
      braces -= 1;
      out += ch;
      continue;
    }
    if (ch === "[") {
      brackets += 1;
      out += ch;
      continue;
    }
    if (ch === "]") {
      if (brackets === 0) continue;
      brackets -= 1;
      out += ch;
      continue;
    }
    out += ch;
  }
  while (brackets > 0) {
    out += "]";
    brackets -= 1;
  }
  while (braces > 0) {
    out += "}";
    braces -= 1;
  }
  return out;
}

function reasonOf(error: unknown): string {
  if (error instanceof QueueRejected) return "Очередь к модели переполнена";
  if (error instanceof UpstreamError) return error.message.slice(0, 240);
  return "Модель не ответила";
}

function isRole(value: unknown): value is LightRole {
  return value === "key" || value === "fill" || value === "rim" || value === "window" || value === "practical";
}

function isFraming(value: unknown): value is FramingKind {
  return value === "closeup" || value === "medium" || value === "wide" || value === "detail";
}

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function requiredText(value: unknown, min: number, max: number): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (trimmed.length < min || trimmed.length > max) return null;
  return trimmed;
}

function optionalText(value: unknown, max: number): string | null {
  if (value === undefined) return "";
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (trimmed.length > max) return null;
  return trimmed;
}

function norm(value: string): string {
  return value.toLowerCase().replace(/ё/g, "е").trim();
}
