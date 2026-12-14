import { describe, expect, it } from "vitest";
import type { AppConfig } from "../src/config.js";
import { makeBrief } from "../src/service.js";

const secret = "sk-test-secret-value";

const config: AppConfig = {
  port: 8781,
  apiKey: secret,
  model: "deepseek-flash",
  apiUrl: "https://api.deepseek.com/chat/completions",
  timeoutMs: 1000,
  temperature: 0.4,
  maxTokens: 2000,
};

const plan = {
  summary: "Тихий портрет.",
  lighting: "Окно слева.",
  location: "Мастерская.",
  shots: [
    { title: "Руки", framing: "Крупно", note: "Глина" },
    { title: "Лицо", framing: "Поясной", note: "Взгляд" },
    { title: "Комната", framing: "Общий", note: "Окно" },
    { title: "Край", framing: "Макро", note: "След" },
  ],
};

function completion(content: unknown, status = 200): Response {
  return new Response(
    JSON.stringify({
      model: "deepseek-flash",
      choices: [{ finish_reason: "stop", message: { role: "assistant", content: typeof content === "string" ? content : JSON.stringify(content) } }],
    }),
    { status, headers: { "Content-Type": "application/json" } },
  );
}

describe("makeBrief", () => {
  it("без ключа не вызывает модель", async () => {
    let called = false;
    const fetchImpl: typeof fetch = async () => {
      called = true;
      return completion(plan);
    };
    const result = await makeBrief({ idea: "портрет" }, { ...config, apiKey: "" }, fetchImpl);
    expect(called).toBe(false);
    expect(result).toMatchObject({ ok: false, status: 503, code: "no_key" });
  });

  it("прячет ключ, если модель повторила его в тексте", async () => {
    const leaked = {
      ...plan,
      lighting: `поставьте софтбокс и не светите ключом ${secret}`,
    };
    const fetchImpl: typeof fetch = async (url, init) => {
      const body = JSON.parse(String(init?.body));
      expect(url).toBe(config.apiUrl);
      expect(body.model).toBe("deepseek-flash");
      expect(body.thinking).toEqual({ type: "disabled" });
      expect(body.response_format).toEqual({ type: "json_object" });
      const headers = new Headers(init?.headers);
      expect(headers.get("authorization")).toBe(`Bearer ${secret}`);
      return completion(leaked);
    };
    const result = await makeBrief({ idea: "портрет", people: 1 }, config, fetchImpl);
    expect(result.ok).toBe(true);
    const packed = JSON.stringify(result);
    expect(packed).not.toContain(secret);
    if (result.ok) expect(result.plan.lighting).toContain("[ключ скрыт]");
  });

  it("битый JSON модели не превращает в выдуманный бриф", async () => {
    const fetchImpl: typeof fetch = async () => completion("это не json");
    const result = await makeBrief({ idea: "портрет" }, config, fetchImpl);
    expect(result).toMatchObject({ ok: false, status: 502, code: "bad_model_json" });
  });

  it("ошибку провайдера очищает от ключа", async () => {
    const fetchImpl: typeof fetch = async () => new Response(`bad ${secret}`, { status: 401 });
    const result = await makeBrief({ idea: "портрет" }, config, fetchImpl);
    expect(result.ok).toBe(false);
    if (!result.ok) {
      expect(result.code).toBe("upstream");
      expect(result.error).not.toContain(secret);
      expect(result.error).toContain("[ключ скрыт]");
    }
  });
});
