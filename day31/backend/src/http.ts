import http from "node:http";
import { parseBriefRequest } from "@day31/shared";
import type { AppConfig } from "./config.js";
import type { ServiceResult } from "./service.js";

export interface ServerDeps {
  config: AppConfig;
  makeBrief: (request: import("@day31/shared").BriefRequest) => Promise<ServiceResult>;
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
      if (!res.headersSent) {
        sendJson(res, status, { ok: false, code: "validation", error: message });
      }
    } finally {
      const path = (req.url || "/").split("?")[0];
      console.log(`${req.method || "GET"} ${path} ${res.statusCode} ${Date.now() - started}ms`);
    }
  });
}

async function route(req: http.IncomingMessage, res: http.ServerResponse, deps: ServerDeps): Promise<void> {
  const path = (req.url || "/").split("?")[0];
  if (req.method === "OPTIONS" && (path === "/api/briefs" || path === "/api/health")) {
    sendEmpty(res, 204);
    return;
  }
  if (req.method === "GET" && path === "/api/health") {
    sendJson(res, 200, {
      ok: true,
      service: "day31-brief",
      model: deps.config.model,
      modelConfigured: Boolean(deps.config.apiKey),
    });
    return;
  }
  if (req.method === "POST" && path === "/api/briefs") {
    const raw = await readBody(req);
    let payload: unknown;
    try {
      payload = JSON.parse(raw);
    } catch {
      sendJson(res, 400, { ok: false, code: "validation", error: "Нужен JSON" });
      return;
    }
    const parsed = parseBriefRequest(payload);
    if (!parsed.ok) {
      sendJson(res, 400, parsed);
      return;
    }
    if (!deps.config.apiKey) {
      sendJson(res, 503, { ok: false, code: "no_key", error: "На сервере не задан ключ модели" });
      return;
    }
    const result = await deps.makeBrief(parsed.request);
    if (!result.ok) {
      sendJson(res, result.status, { ok: false, code: result.code, error: result.error });
      return;
    }
    sendJson(res, 200, { ok: true, model: result.model, plan: result.plan });
    return;
  }
  sendJson(res, 404, { ok: false, code: "validation", error: "Такого адреса нет" });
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
  const payload = JSON.stringify(body);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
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
