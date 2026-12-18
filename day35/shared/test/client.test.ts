import { describe, expect, it } from "vitest";
import { createAssistantClient } from "../src/index.js";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("клиент помощника", () => {
  it("отправляет канал и не шлёт пустое сообщение", async () => {
    const seen: unknown[] = [];
    const fetchImpl: typeof fetch = async (url, init) => {
      seen.push({ url: String(url), body: init?.body ? JSON.parse(String(init.body)) : null });
      return jsonResponse({
        ok: true,
        model: "deepseek-flash",
        reply: "два",
        channel: "web",
        pending: null,
        tools: [],
        citations: [],
      });
    };
    const client = createAssistantClient({ baseUrl: "http://brief.test/", fetchImpl });
    const empty = await client.ask({ message: "  ", channel: "web" });
    expect(empty).toMatchObject({ ok: false, code: "validation" });
    const result = await client.ask({ message: "Сколько брифов?", channel: "web", history: [] });
    expect(result.ok).toBe(true);
    expect(seen).toEqual([
      { url: "http://brief.test/api/assistant", body: { message: "Сколько брифов?", channel: "web" } },
    ]);
  });

  it("подтверждение уходит отдельным адресом и без тела брифа", async () => {
    let seen = "";
    const fetchImpl: typeof fetch = async (_url, init) => {
      seen = String(init?.body);
      return jsonResponse({
        ok: true,
        decision: "confirm",
        applied: true,
        message: "Бриф «Рассвет» записан.",
        brief: {
          id: "b-1",
          title: "Рассвет",
          idea: "портрет",
          mood: "",
          people: 1,
          lighting: "",
          location: "мастерская",
          status: "draft",
          shots: [],
        },
      });
    };
    const client = createAssistantClient({ baseUrl: "http://brief.test", fetchImpl });
    const result = await client.confirm({ actionId: "act-1", decision: "confirm" });
    expect(JSON.parse(seen)).toEqual({ actionId: "act-1", decision: "confirm" });
    expect(result).toMatchObject({ ok: true, applied: true, brief: { title: "Рассвет" } });
  });

  it("сетевую ошибку отдаёт как network", async () => {
    const fetchImpl: typeof fetch = async () => {
      throw new Error("connect ECONNREFUSED");
    };
    const client = createAssistantClient({ baseUrl: "http://127.0.0.1:9", fetchImpl });
    expect(await client.health()).toEqual({ ok: false, code: "network", error: "Сервер не ответил" });
  });
});
