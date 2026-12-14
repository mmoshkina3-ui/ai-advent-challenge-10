import { describe, expect, it } from "vitest";
import type { BriefClient } from "@day31/shared";
import { runMobileSubmit } from "../src/run.js";

describe("телефонный запрос", () => {
  it("без адреса сервера не вызывает API", async () => {
    let called = false;
    const client: BriefClient = {
      async health() {
        return { ok: false, code: "network", error: "нет" };
      },
      async createBrief() {
        called = true;
        return { ok: false, code: "upstream", error: "нельзя" };
      },
    };
    const result = await runMobileSubmit(client, { baseUrl: "  ", idea: "портрет" });
    expect(called).toBe(false);
    expect(result).toEqual({ ok: false, code: "validation", error: "Укажите адрес сервера" });
  });

  it("с адресом отправляет ту же форму, что и сайт", async () => {
    let seen: unknown;
    const client: BriefClient = {
      async health() {
        return { ok: true, service: "day31-brief", model: "deepseek-flash", modelConfigured: true };
      },
      async createBrief(request) {
        seen = request;
        return { ok: false, code: "no_key", error: "На сервере не задан ключ модели" };
      },
    };
    const result = await runMobileSubmit(client, { baseUrl: "http://127.0.0.1:8781", idea: "портрет", mood: "тихий", people: "1" });
    expect(seen).toEqual({ idea: "портрет", mood: "тихий", people: 1 });
    expect(result).toMatchObject({ ok: false, code: "no_key" });
  });
});
