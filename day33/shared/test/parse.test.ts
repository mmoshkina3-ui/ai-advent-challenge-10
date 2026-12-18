import { describe, expect, it } from "vitest";
import { describePending, parseAsk, parseConfirm } from "../src/index.js";

describe("проверка запроса", () => {
  it("пустое сообщение не проходит", () => {
    expect(parseAsk({ message: "  ", channel: "web" })).toMatchObject({
      ok: false,
      code: "validation",
      error: "Напишите сообщение",
    });
  });

  it("оставляет последние 8 реплик и канал", () => {
    const history = Array.from({ length: 10 }, (_, index) => ({ role: index % 2 ? "assistant" : "user", content: `реплика ${index}` }));
    const parsed = parseAsk({ message: "привет", channel: "mobile", history });
    expect(parsed.ok).toBe(true);
    if (!parsed.ok) return;
    expect(parsed.request.channel).toBe("mobile");
    expect(parsed.request.history).toHaveLength(8);
    expect(parsed.request.history?.[0]?.content).toBe("реплика 2");
  });

  it("подтверждение берёт только actionId и decision", () => {
    const parsed = parseConfirm({ actionId: " act-1 ", decision: "confirm", title: "Чужое название" });
    expect(parsed).toEqual({ ok: true, request: { actionId: "act-1", decision: "confirm" } });
  });

  it("текст ожидания подтверждения говорит, что список ещё не меняется", () => {
    const text = describePending({
      actionId: "act-1",
      kind: "create_brief",
      summary: "Создать бриф «Рассвет». Запись не сделана.",
      preview: { title: "Рассвет", idea: "портрет у окна" },
    });
    expect(text).toContain("Рассвет");
    expect(text).toContain("список брифов не изменится");
  });
});
