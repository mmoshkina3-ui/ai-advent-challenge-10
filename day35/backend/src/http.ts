import http from "node:http";
import { parseAsk, parseConfirm } from "@day35/shared";
import type { GateResponse } from "./gate.js";
import type { AppConfig } from "./config.js";
import { handleMonitorRoute, type MonitorDeps } from "./monitor-http.js";
import { isLightPreset } from "@day35/shared";
import type { PendingBook } from "./pending.js";
import type { ShootPlanService } from "./shoot.js";
import type { BriefStore } from "./store.js";

export interface ServerDeps extends MonitorDeps {
  config: AppConfig;
  store: BriefStore;
  pending: PendingBook;
  plans: ShootPlanService;
  ask: (request: import("@day35/shared").AskRequest) => Promise<GateResponse>;
}

const BODY_LIMIT = 65_536;

export function createServer(deps: ServerDeps): http.Server {
  return http.createServer(async (req, res) => {
    const started = Date.now();
    try {
      await route(req, res, deps);
    } catch (error) {
      const status = error instanceof BodyError ? error.statusCode : 500;
      const message = error instanceof BodyError ? error.message : "Внутренняя ошибка сервера";
      if (!res.headersSent) sendJson(res, status, { ok: false, code: "validation", error: message });
    } finally {
      const path = (req.url || "/").split("?")[0];
      console.log(`${req.method || "GET"} ${path} ${res.statusCode} ${Date.now() - started}ms`);
    }
  });
}

async function route(req: http.IncomingMessage, res: http.ServerResponse, deps: ServerDeps): Promise<void> {
  const url = new URL(req.url || "/", "http://127.0.0.1");
  const path = url.pathname;
  if (req.method === "OPTIONS" && (path.startsWith("/api/") || path === "/metrics")) {
    sendEmpty(res, 204);
    return;
  }
  if (req.method === "GET" && (path === "/metrics" || path.startsWith("/api/monitoring") || path.startsWith("/api/observer"))) {
    const extra = await handleMonitorRoute("GET", url, undefined, deps);
    if (extra) {
      sendRaw(res, extra.status, extra.contentType, extra.body);
      return;
    }
  }
  if (req.method === "POST" && (path.startsWith("/api/monitoring") || path.startsWith("/api/observer"))) {
    const payload = await readJson(req, res);
    if (payload === undefined) return;
    const extra = await handleMonitorRoute("POST", url, payload, deps);
    if (extra) {
      sendRaw(res, extra.status, extra.contentType, extra.body);
      return;
    }
  }
  if (req.method === "GET" && path === "/api/health") {
    sendJson(res, 200, {
      ok: true,
      service: "day35-shoot-plan",
      model: deps.config.model,
      modelConfigured: Boolean(deps.config.apiKey),
    });
    return;
  }
  if (req.method === "GET" && path === "/api/briefs") {
    sendJson(res, 200, { ok: true, briefs: deps.store.list() });
    return;
  }
  if (req.method === "POST" && path === "/api/assistant") {
    const payload = await readJson(req, res);
    if (payload === undefined) return;
    const parsed = parseAsk(payload);
    if (!parsed.ok) {
      sendJson(res, 400, parsed);
      return;
    }
    const headerUser = headerValue(req.headers["x-user-id"]);
    const headerProfile = headerValue(req.headers["x-cost-profile"]);
    if (headerUser) parsed.request.userId = headerUser.slice(0, 80);
    else if (!parsed.request.userId) parsed.request.userId = clientIp(req);
    if (headerProfile === "baseline" || headerProfile === "optimized") parsed.request.profile = headerProfile;
    const result = await deps.ask(parsed.request);
    sendJson(res, result.status, result.body, result.headers);
    return;
  }
  const shotMatch = path.match(/^\/api\/briefs\/([A-Za-z0-9_-]+)\/shoot-plan\/shots\/([A-Za-z0-9_-]+)$/);
  if (shotMatch && req.method === "PATCH") {
    const briefId = decodeURIComponent(shotMatch[1] || "");
    const shotId = decodeURIComponent(shotMatch[2] || "");
    const payload = await readJson(req, res);
    if (payload === undefined) return;
    const body = payload && typeof payload === "object" && !Array.isArray(payload) ? payload as Record<string, unknown> : null;
    if (!body || typeof body.done !== "boolean") {
      sendJson(res, 400, { ok: false, code: "validation", error: "Поле done должно быть true или false" });
      return;
    }
    if (!deps.store.get(briefId)) {
      sendJson(res, 404, { ok: false, code: "not_found", error: "Бриф не найден" });
      return;
    }
    const plan = deps.store.markShot(briefId, shotId, body.done);
    if (!plan) {
      sendJson(res, 404, { ok: false, code: "not_found", error: "Кадр режиссёрского плана не найден" });
      return;
    }
    sendJson(res, 200, { ok: true, plan });
    return;
  }
  const planMatch = path.match(/^\/api\/briefs\/([A-Za-z0-9_-]+)\/shoot-plan$/);
  if (planMatch && (req.method === "GET" || req.method === "POST")) {
    const briefId = decodeURIComponent(planMatch[1] || "");
    const brief = deps.store.get(briefId);
    if (!brief) {
      sendJson(res, 404, { ok: false, code: "not_found", error: "Бриф не найден" });
      return;
    }
    if (req.method === "GET") {
      sendJson(res, 200, { ok: true, plan: deps.store.getPlan(briefId) ?? null, cached: false });
      return;
    }
    const payload = await readJson(req, res);
    if (payload === undefined) return;
    const body = payload && typeof payload === "object" && !Array.isArray(payload) ? payload as Record<string, unknown> : {};
    if (body.preset !== undefined && !isLightPreset(body.preset)) {
      sendJson(res, 400, { ok: false, code: "validation", error: "Пресет должен быть original, golden_hour, cool_daylight или dramatic_studio" });
      return;
    }
    const preset = isLightPreset(body.preset) ? body.preset : "original";
    const result = await deps.plans.generate(brief, preset, body.refresh === true);
    sendJson(res, 200, { ok: true, plan: result.plan, cached: result.cached, source: result.source });
    return;
  }
  if (req.method === "POST" && path === "/api/assistant/confirm") {
    const payload = await readJson(req, res);
    if (payload === undefined) return;
    const parsed = parseConfirm(payload);
    if (!parsed.ok) {
      sendJson(res, 400, parsed);
      return;
    }
    const decided = deps.pending.decide(parsed.request.actionId, parsed.request.decision, deps.store);
    if (!decided.ok) {
      sendJson(res, decided.status, { ok: false, code: decided.code, error: decided.error });
      return;
    }
    if (decided.applied) deps.hub.cache.clear();
    sendJson(res, 200, {
      ok: true,
      decision: decided.decision,
      applied: decided.applied,
      brief: decided.brief,
      message: decided.message,
    });
    return;
  }
  sendJson(res, 404, { ok: false, code: "validation", error: "Такого адреса нет" });
}

async function readJson(req: http.IncomingMessage, res: http.ServerResponse): Promise<unknown | undefined> {
  const raw = await readBody(req);
  if (!raw.trim()) return {};
  try {
    return JSON.parse(raw);
  } catch {
    sendJson(res, 400, { ok: false, code: "validation", error: "Нужен JSON" });
    return undefined;
  }
}

class BodyError extends Error {
  statusCode: number;
  constructor(message: string, statusCode: number) {
    super(message);
    this.statusCode = statusCode;
  }
}

function readBody(req: http.IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let size = 0;
    let settled = false;
    const fail = (error: Error) => {
      if (settled) return;
      settled = true;
      reject(error);
    };
    req.on("data", (chunk: Buffer) => {
      size += chunk.length;
      if (size > BODY_LIMIT) {
        fail(new BodyError("Тело запроса больше 64 КБ", 413));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      if (settled) return;
      settled = true;
      resolve(Buffer.concat(chunks).toString("utf8"));
    });
    req.on("error", (error) => fail(error));
  });
}

function sendJson(res: http.ServerResponse, status: number, body: unknown, extra?: Record<string, string>): void {
  sendRaw(res, status, "application/json; charset=utf-8", JSON.stringify(body), extra);
}

function sendRaw(res: http.ServerResponse, status: number, contentType: string, payload: string, extra?: Record<string, string>): void {
  res.writeHead(status, {
    "Content-Type": contentType,
    "Content-Length": Buffer.byteLength(payload),
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept, X-User-Id, X-Cost-Profile",
    "Access-Control-Expose-Headers": "Retry-After",
    "Cache-Control": "no-store",
    ...extra,
  });
  res.end(payload);
}

function sendEmpty(res: http.ServerResponse, status: number): void {
  res.writeHead(status, {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, PATCH, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept, X-User-Id, X-Cost-Profile",
    "Access-Control-Expose-Headers": "Retry-After",
    "Cache-Control": "no-store",
  });
  res.end();
}

function headerValue(value: string | string[] | undefined): string {
  const raw = Array.isArray(value) ? value[0] : value;
  return typeof raw === "string" ? raw.trim() : "";
}

function clientIp(req: http.IncomingMessage): string {
  const forwarded = headerValue(req.headers["x-forwarded-for"]);
  if (forwarded) return forwarded.split(",")[0]?.trim() || "unknown";
  return req.socket.remoteAddress || "unknown";
}
