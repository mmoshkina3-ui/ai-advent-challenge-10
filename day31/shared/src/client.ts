import { briefRequestFromForm, parsePlan } from "./brief.js";
import type { BriefClient, BriefErrorBody, BriefFormInput, BriefRequest, BriefSuccess, HealthResult } from "./types.js";

export interface ClientOptions {
  baseUrl: string;
  fetchImpl?: typeof fetch;
}

export function createBriefClient(options: ClientOptions): BriefClient {
  const base = options.baseUrl.replace(/\/$/, "");
  const fetchImpl = options.fetchImpl ?? fetch;

  return {
    async health(): Promise<HealthResult> {
      const response = await request(fetchImpl, `${base}/api/health`);
      if (!response.ok) {
        return {
          ok: false,
          code: response.code === "network" ? "network" : "upstream",
          error: response.error,
        };
      }
      const body = response.body;
      if (!body || typeof body !== "object" || Array.isArray(body)) {
        return { ok: false, code: "upstream", error: "Сервер вернул здоровье не объектом" };
      }
      const record = body as Record<string, unknown>;
      if (record.ok !== true || record.service !== "day31-brief" || typeof record.model !== "string" || typeof record.modelConfigured !== "boolean") {
        return { ok: false, code: "upstream", error: "Сервер вернул здоровье не по формату" };
      }
      return {
        ok: true,
        service: "day31-brief",
        model: record.model,
        modelConfigured: record.modelConfigured,
      };
    },

    async createBrief(brief: BriefRequest): Promise<BriefSuccess | BriefErrorBody> {
      const response = await request(fetchImpl, `${base}/api/briefs`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(brief),
      });
      if (!response.ok) return response;
      return readSuccess(response.body);
    },
  };
}

export async function submitBrief(client: BriefClient, form: BriefFormInput): Promise<BriefSuccess | BriefErrorBody> {
  const parsed = briefRequestFromForm(form);
  if (!parsed.ok) return parsed;
  return client.createBrief(parsed.request);
}

function readSuccess(body: unknown): BriefSuccess | BriefErrorBody {
  if (!body || typeof body !== "object" || Array.isArray(body)) {
    return { ok: false, code: "upstream", error: "Сервер вернул не объект" };
  }
  const record = body as Record<string, unknown>;
  if (record.ok === false) {
    return readError(record);
  }
  if (record.ok !== true || typeof record.model !== "string" || !record.model.trim()) {
    return { ok: false, code: "upstream", error: "Сервер вернул бриф не по формату" };
  }
  const plan = parsePlan(record.plan);
  if (!plan.ok) {
    return { ok: false, code: "bad_model_json", error: `Сервер вернул бриф не по формату: ${plan.error}` };
  }
  return { ok: true, model: record.model.trim(), plan: plan.plan };
}

function readError(record: Record<string, unknown>): BriefErrorBody {
  const error = typeof record.error === "string" && record.error.trim() ? record.error.trim() : "Сервер вернул ошибку";
  const code = record.code;
  if (code === "validation" || code === "no_key" || code === "upstream" || code === "bad_model_json" || code === "network") {
    return { ok: false, code, error };
  }
  return { ok: false, code: "upstream", error };
}

async function request(
  fetchImpl: typeof fetch,
  url: string,
  init?: RequestInit,
): Promise<{ ok: true; body: unknown } | BriefErrorBody> {
  let response: Response;
  try {
    response = await fetchImpl(url, init);
  } catch {
    return { ok: false, code: "network", error: "Сервер не ответил" };
  }
  const raw = await response.text();
  if (!raw.trim()) {
    return { ok: false, code: "upstream", error: `Пустой ответ сервера, HTTP ${response.status}` };
  }
  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return { ok: false, code: "upstream", error: "Сервер вернул не JSON" };
  }
  if (!response.ok) {
    if (body && typeof body === "object" && !Array.isArray(body)) {
      return readError(body as Record<string, unknown>);
    }
    return { ok: false, code: "upstream", error: `Сервер ответил HTTP ${response.status}` };
  }
  return { ok: true, body };
}
