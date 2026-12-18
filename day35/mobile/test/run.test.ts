import { describe, expect, it } from "vitest";
import { CONFIRM_BUTTON, REJECT_BUTTON, describePending, type AssistantClient } from "@day35/shared";
import { runMobileAsk, runMobileDecision } from "../src/run.js";

const message = "  Сколько брифов? ";

describe("телефонный помощник", () => {
  it("без адреса сервера не вызывает API", async () => {
    let called = false;
    const client = fakeClient(() => {
      called = true;
    });
    const result = await runMobileAsk(client, { baseUrl: "  ", message, history: [] });
    expect(called).toBe(false);
    expect(result).toEqual({ ok: false, code: "validation", error: "Укажите адрес сервера" });
  });

  it("шлёт тот же текст, что сайт, но с каналом mobile, и подтверждает той же кнопкой", async () => {
    const seen: unknown[] = [];
    const client = fakeClient((value) => seen.push(value));
    const asked = await runMobileAsk(client, { baseUrl: "http://127.0.0.1:8785", message, history: [] });
    expect(asked.ok).toBe(true);
    if (!asked.ok) return;
    expect(describePending(asked.pending!)).toContain("не изменится");
    expect(CONFIRM_BUTTON).toBe("Подтвердить");
    expect(REJECT_BUTTON).toBe("Отменить");
    const decided = await runMobileDecision(client, {
      baseUrl: "http://127.0.0.1:8785",
      actionId: asked.pending!.actionId,
      decision: "confirm",
    });
    expect(decided).toMatchObject({ ok: true, applied: false });
    expect(seen).toEqual([
      { message: "Сколько брифов?", history: [], channel: "mobile" },
      { actionId: "act-1", decision: "confirm" },
    ]);
  });
});

function fakeClient(onCall: (value: unknown) => void): AssistantClient {
  return {
    async health() {
      return { ok: true, service: "day35-shoot-plan", model: "deepseek-flash", modelConfigured: true };
    },
    async listBriefs() {
      return { ok: true, briefs: [] };
    },
    async ask(request) {
      onCall(request);
      return {
        ok: true,
        model: "deepseek-flash",
        reply: "Ждёт подтверждения",
        channel: request.channel,
        pending: {
          actionId: "act-1",
          kind: "create_brief",
          summary: "Создать бриф «Рассвет». Запись не сделана.",
          preview: { title: "Рассвет" },
        },
        tools: [],
        citations: [],
      };
    },
    async confirm(request) {
      onCall(request);
      return { ok: true, decision: request.decision, applied: false, brief: null, message: "отменено" };
    },
  };
}
