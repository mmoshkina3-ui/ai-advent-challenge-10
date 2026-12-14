import { describe, expect, it } from "vitest";
import { createBriefClient, submitBrief } from "../src/client.js";

const plan = {
  summary: "Тихий портрет.",
  lighting: "Окно слева.",
  location: "Мастерская.",
  shots: [
    { title: "Руки", framing: "Крупно", note: "Глина" },
    { title: "Лицо", framing: "Поясной", note: "Взгляд" },
    { title: "Комната", framing: "Общий", note: "Окно" },
  ],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("createBriefClient", () => {
  it("отправляет тот же JSON, что ждёт сервер", async () => {
    let seen = "";
    const fetchImpl: typeof fetch = async (_url, init) => {
      seen = String(init?.body);
      return jsonResponse({ ok: true, model: "deepseek-flash", plan });
    };
    const client = createBriefClient({ baseUrl: "http://brief.test", fetchImpl });
    const result = await submitBrief(client, { idea: "портрет", mood: "тихий", people: "1" });
    expect(JSON.parse(seen)).toEqual({ idea: "портрет", mood: "тихий", people: 1 });
    expect(result.ok).toBe(true);
  });

  it("пустую идею не отправляет", async () => {
    let called = false;
    const fetchImpl: typeof fetch = async () => {
      called = true;
      return jsonResponse({});
    };
    const client = createBriefClient({ baseUrl: "http://brief.test", fetchImpl });
    const result = await submitBrief(client, { idea: "  " });
    expect(called).toBe(false);
    expect(result).toMatchObject({ ok: false, code: "validation", error: "Опишите идею съёмки" });
  });

  it("сетевую ошибку отдаёт как network", async () => {
    const fetchImpl: typeof fetch = async () => {
      throw new Error("connect ECONNREFUSED");
    };
    const client = createBriefClient({ baseUrl: "http://127.0.0.1:9", fetchImpl });
    const health = await client.health();
    expect(health).toEqual({ ok: false, code: "network", error: "Сервер не ответил" });
  });
});
