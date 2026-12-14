import http from "node:http";
import { afterEach, describe, expect, it } from "vitest";
import type { AppConfig } from "../src/config.js";
import { createServer } from "../src/http.js";
import type { ServiceResult } from "../src/service.js";

const secret = "sk-http-secret";

const config: AppConfig = {
  port: 0,
  apiKey: secret,
  model: "deepseek-flash",
  apiUrl: "https://api.deepseek.com/chat/completions",
  timeoutMs: 1000,
  temperature: 0.4,
  maxTokens: 200,
};

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

async function listen(makeBrief: () => Promise<ServiceResult>, apiKey = secret): Promise<number> {
  const server = createServer({ config: { ...config, apiKey }, makeBrief: async () => makeBrief() });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("no port");
  return address.port;
}

describe("HTTP API", () => {
  it("health не содержит ключ", async () => {
    const port = await listen(async () => ({ ok: false, status: 500, code: "upstream", error: "не вызывалось" }));
    const response = await fetch(`http://127.0.0.1:${port}/api/health`);
    const text = await response.text();
    expect(response.status).toBe(200);
    expect(text).not.toContain(secret);
    expect(JSON.parse(text)).toEqual({
      ok: true,
      service: "day31-brief",
      model: "deepseek-flash",
      modelConfigured: true,
    });
  });

  it("пустая идея даёт 400 и не зовёт модель", async () => {
    let called = false;
    const port = await listen(async () => {
      called = true;
      return { ok: false, status: 500, code: "upstream", error: "нельзя" };
    });
    const response = await fetch(`http://127.0.0.1:${port}/api/briefs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ idea: "  " }),
    });
    expect(response.status).toBe(400);
    expect(called).toBe(false);
    const body = await response.json();
    expect(body).toMatchObject({ ok: false, code: "validation", error: "Опишите идею съёмки" });
  });

  it("без ключа отвечает 503 и не зовёт модель", async () => {
    let called = false;
    const port = await listen(async () => {
      called = true;
      return { ok: true, status: 200, model: "deepseek-flash", plan: emptyPlan() };
    }, "");
    const response = await fetch(`http://127.0.0.1:${port}/api/briefs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ idea: "портрет у окна" }),
    });
    expect(response.status).toBe(503);
    expect(called).toBe(false);
    expect(await response.json()).toMatchObject({ ok: false, code: "no_key" });
  });
});

function emptyPlan() {
  return {
    summary: "x",
    lighting: "y",
    location: "z",
    shots: [
      { title: "a", framing: "b", note: "c" },
      { title: "d", framing: "e", note: "f" },
      { title: "g", framing: "h", note: "i" },
    ],
  };
}
