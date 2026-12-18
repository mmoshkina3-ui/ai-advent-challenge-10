import { describe, expect, it } from "vitest";
import { parseEnvFile, resolveConfig } from "../src/config.js";

describe("конфиг", () => {
  it("плейсхолдер ключа считает ключ пустым и берёт порт дня 33", () => {
    const config = resolveConfig({ PORT: "8784" }, [parseEnvFile("DEEPSEEK_API_KEY=сюда_ключ\n")]);
    expect(config.apiKey).toBe("");
    expect(config.port).toBe(8784);
    expect(config.model).toBe("deepseek-flash");
    expect(config.temperature).toBe(0.2);
  });

  it("переменная окружения перекрывает файл", () => {
    const config = resolveConfig({ DEEPSEEK_API_KEY: "sk-from-env", ASSISTANT_TEMPERATURE: "0.1" }, [
      { DEEPSEEK_API_KEY: "sk-from-file", PORT: "9000" },
    ]);
    expect(config.apiKey).toBe("sk-from-env");
    expect(config.port).toBe(9000);
    expect(config.temperature).toBe(0.1);
  });
});
