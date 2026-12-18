import http from "node:http";
import { parseAsk, parseConfirm } from "@day33/shared";
import type { TurnResult } from "./agent.js";
import type { AppConfig } from "./config.js";
import { handleMonitorRoute, type MonitorDeps } from "./monitor-http.js";
import type { PendingBook } from "./pending.js";
import type { BriefStore } from "./store.js";

export interface ServerDeps extends MonitorDeps {
  config: AppConfig;
  store: BriefStore;
  pending: PendingBook;
  ask: (request: import("@day33/shared").AskRequest) => Promise<TurnResult>;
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
      service: "day33-assistant",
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
    if (!deps.config.apiKey) {
      sendJson(res, 503, { ok: false, code: "no_key", error: "На сервере не задан ключ модели" });
      return;
    }
    const result = await deps.ask(parsed.request);
    if (!result.ok) {
      sendJson(res, result.status, { ok: false, code: result.code, error: result.error });
      return;
    }
    sendJson(res, 200, result.body);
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

function sendJson(res: http.ServerResponse, status: number, body: unknown): void {
  sendRaw(res, status, "application/json; charset=utf-8", JSON.stringify(body));
}

function sendRaw(res: http.ServerResponse, status: number, contentType: string, payload: string): void {
  res.writeHead(status, {
    "Content-Type": contentType,
    "Content-Length": Buffer.byteLength(payload),
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept",
    "Cache-Control": "no-store",
  });
  res.end(payload);
}

function sendEmpty(res: http.ServerResponse, status: number): void {
  res.writeHead(status, {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type, Accept",
    "Cache-Control": "no-store",
  });
  res.end();
}
