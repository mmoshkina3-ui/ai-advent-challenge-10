import { describe, expect, it } from "vitest";
import { parseEnvFile, resolveConfig } from "../src/config.js";

describe("resolveConfig", () => {
  it("считает плейсхолдер отсутствующим ключом", () => {
    const config = resolveConfig({}, [{ DEEPSEEK_API_KEY: "сюда_ключ", LLM_MODEL: "deepseek-flash" }]);
    expect(config.apiKey).toBe("");
    expect(config.model).toBe("deepseek-flash");
    expect(config.port).toBe(8781);
  });

  it("окружение важнее файла", () => {
    const config = resolveConfig(
      { DEEPSEEK_API_KEY: "from-env", PORT: "9000" },
      [{ DEEPSEEK_API_KEY: "from-file", PORT: "1" }],
    );
    expect(config.apiKey).toBe("from-env");
    expect(config.port).toBe(9000);
  });

  it("читает строки .env", () => {
    expect(parseEnvFile("# comment\nDEEPSEEK_MODEL=\"deepseek-flash\"\n\nPORT=8781\n")).toEqual({
      DEEPSEEK_MODEL: "deepseek-flash",
      PORT: "8781",
    });
  });
});
