import { parseShootPlan } from "./plan.js";
import { parseAsk, parseBrief, parseBriefList, parseConfirm, parsePending, readError } from "./parse.js";
import type {
  AskRequest,
  AskSuccess,
  AssistantClient,
  BriefListSuccess,
  ConfirmRequest,
  ConfirmSuccess,
  ErrorBody,
  HealthResult,
  LightPreset,
  ShootPlanSuccess,
  ToolTraceItem,
} from "./types.js";

export interface ClientOptions {
  baseUrl: string;
  fetchImpl?: typeof fetch;
}

export function createAssistantClient(options: ClientOptions): AssistantClient {
  const base = options.baseUrl.replace(/\/$/, "");
  const fetchImpl = options.fetchImpl ?? fetch;

  return {
    async health(): Promise<HealthResult> {
      const response = await request(fetchImpl, `${base}/api/health`);
      if (!response.ok) {
        return { ok: false, code: response.code === "network" ? "network" : "upstream", error: response.error };
      }
      const body = asRecord(response.body);
      if (!body || body.ok !== true || body.service !== "day35-shoot-plan" || typeof body.model !== "string" || typeof body.modelConfigured !== "boolean") {
        return { ok: false, code: "upstream", error: "Сервер вернул здоровье не по формату" };
      }
      return { ok: true, service: "day35-shoot-plan", model: body.model, modelConfigured: body.modelConfigured };
    },

    async listBriefs(): Promise<BriefListSuccess | ErrorBody> {
      const response = await request(fetchImpl, `${base}/api/briefs`);
      if (!response.ok) return response;
      return parseBriefList(response.body);
    },

    async ask(input: AskRequest): Promise<AskSuccess | ErrorBody> {
      const parsed = parseAsk(input);
      if (!parsed.ok) return parsed;
      const response = await request(fetchImpl, `${base}/api/assistant`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(parsed.request),
      });
      if (!response.ok) return response;
      return readAsk(response.body);
    },

    async getShootPlan(id: string): Promise<ShootPlanSuccess | ErrorBody> {
      return readPlan(await request(fetchImpl, `${base}/api/briefs/${encodeURIComponent(id)}/shoot-plan`));
    },

    async createShootPlan(id: string, preset?: LightPreset): Promise<ShootPlanSuccess | ErrorBody> {
      return readPlan(await request(fetchImpl, `${base}/api/briefs/${encodeURIComponent(id)}/shoot-plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(preset ? { preset } : {}),
      }));
    },

    async markShot(id: string, shotId: string, done: boolean): Promise<ShootPlanSuccess | ErrorBody> {
      return readPlan(await request(fetchImpl, `${base}/api/briefs/${encodeURIComponent(id)}/shoot-plan/shots/${encodeURIComponent(shotId)}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({ done }),
      }));
    },

    async confirm(input: ConfirmRequest): Promise<ConfirmSuccess | ErrorBody> {
      const parsed = parseConfirm(input);
      if (!parsed.ok) return parsed;
      const response = await request(fetchImpl, `${base}/api/assistant/confirm`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(parsed.request),
      });
      if (!response.ok) return response;
      return readConfirm(response.body);
    },
  };
}

function readAsk(value: unknown): AskSuccess | ErrorBody {
  const body = asRecord(value);
  if (!body) return { ok: false, code: "upstream", error: "Сервер вернул не объект" };
  if (body.ok === false) return readError(body);
  if (body.ok !== true || typeof body.reply !== "string" || typeof body.model !== "string") {
    return { ok: false, code: "upstream", error: "Сервер вернул ответ не по формату" };
  }
  if (body.channel !== "web" && body.channel !== "mobile") {
    return { ok: false, code: "upstream", error: "Сервер вернул канал не по формату" };
  }
  const pending = parsePending(body.pending);
  if (pending === undefined) return { ok: false, code: "upstream", error: "Сервер вернул подтверждение не по формату" };
  if (!Array.isArray(body.tools) || !Array.isArray(body.citations)) {
    return { ok: false, code: "upstream", error: "Сервер вернул следы инструментов не по формату" };
  }
  const tools: ToolTraceItem[] = [];
  for (const item of body.tools) {
    const row = asRecord(item);
    if (!row || typeof row.name !== "string" || typeof row.ok !== "boolean" || typeof row.summary !== "string") {
      return { ok: false, code: "upstream", error: "Сервер вернул след инструмента не по формату" };
    }
    tools.push({ name: row.name, ok: row.ok, summary: row.summary });
  }
  const citations = [];
  for (const item of body.citations) {
    const row = asRecord(item);
    if (!row || typeof row.id !== "string" || typeof row.title !== "string") {
      return { ok: false, code: "upstream", error: "Сервер вернул фрагмент не по формату" };
    }
    citations.push({ id: row.id, title: row.title });
  }
  return {
    ok: true,
    model: body.model,
    reply: body.reply,
    channel: body.channel,
    pending,
    tools,
    citations,
    cached: body.cached === true,
    modelTier: body.modelTier === "cheap" || body.modelTier === "primary" ? body.modelTier : undefined,
    degraded: body.degraded === true,
    degradedReason: typeof body.degradedReason === "string" ? body.degradedReason : undefined,
    profile: body.profile === "baseline" || body.profile === "optimized" ? body.profile : undefined,
  };
}

function readPlan(value: { ok: true; body: unknown } | ErrorBody): ShootPlanSuccess | ErrorBody {
  if (!value.ok) return value;
  const body = asRecord(value.body);
  if (!body) return { ok: false, code: "upstream", error: "Сервер вернул не объект" };
  if (body.ok === false) return readError(body);
  if (body.plan === null) return { ok: true, plan: null, cached: false };
  const plan = parseShootPlan(body.plan);
  if (!plan) return { ok: false, code: "upstream", error: "Сервер вернул план не по формату" };
  return { ok: true, plan, cached: body.cached === true };
}

function readConfirm(value: unknown): ConfirmSuccess | ErrorBody {
  const body = asRecord(value);
  if (!body) return { ok: false, code: "upstream", error: "Сервер вернул не объект" };
  if (body.ok === false) return readError(body);
  if (body.ok !== true || (body.decision !== "confirm" && body.decision !== "reject") || typeof body.applied !== "boolean") {
    return { ok: false, code: "upstream", error: "Сервер вернул подтверждение не по формату" };
  }
  if (typeof body.message !== "string" || !body.message.trim()) {
    return { ok: false, code: "upstream", error: "Сервер вернул подтверждение без текста" };
  }
  if (body.brief === null) {
    return { ok: true, decision: body.decision, applied: body.applied, brief: null, message: body.message };
  }
  const brief = parseBrief(body.brief);
  if (!brief) return { ok: false, code: "upstream", error: "Сервер вернул бриф не по формату" };
  return { ok: true, decision: body.decision, applied: body.applied, brief, message: body.message };
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

async function request(
  fetchImpl: typeof fetch,
  url: string,
  init?: RequestInit,
): Promise<{ ok: true; body: unknown } | ErrorBody> {
  let response: Response;
  try {
    response = await fetchImpl(url, init);
  } catch {
    return { ok: false, code: "network", error: "Сервер не ответил" };
  }
  const raw = await response.text();
  if (!raw.trim()) return { ok: false, code: "upstream", error: `Пустой ответ сервера, HTTP ${response.status}` };
  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return { ok: false, code: "upstream", error: "Сервер вернул не JSON" };
  }
  if (!response.ok) {
    const record = asRecord(body);
    if (record) return readError(record);
    return { ok: false, code: "upstream", error: `Сервер ответил HTTP ${response.status}` };
  }
  return { ok: true, body };
}
