import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const day31 = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repo = path.resolve(day31, "..");

describe("деплой дня 31", () => {
  it("compose поднимает сервисы сам и не содержит адрес сервера", () => {
    const compose = fs.readFileSync(path.join(day31, "docker-compose.yml"), "utf8");
    expect(compose).toContain("restart: unless-stopped");
    expect(compose).toContain("dockerfile: backend/Dockerfile");
    expect(compose).toContain("dockerfile: frontend/Dockerfile");
    expect(compose.replaceAll("127.0.0.1", "")).not.toMatch(/\d{1,3}(?:\.\d{1,3}){3}/);
  });

  it("workflow лежит в корне и ограничен днём 31", () => {
    const workflowPath = path.join(repo, ".github/workflows/day31.yml");
    const workflow = fs.readFileSync(workflowPath, "utf8");
    expect(workflow).toContain("branches: [main]");
    expect(workflow).toContain("day31/**");
    expect(workflow).toContain("secrets.VPS_HOST");
    expect(workflow).toContain("secrets.VPS_SSH_KEY");
    expect(workflow).toContain("secrets.DEEPSEEK_API_KEY");
    expect(workflow).toContain("name: day31-mobile-apk");
    expect(workflow).toContain("assembleDebug");
    expect(workflow).not.toContain("day30");
    expect(workflow).not.toMatch(/\d{1,3}(?:\.\d{1,3}){3}/);
    const deploy = workflow.slice(workflow.indexOf("\n  deploy:"));
    expect(deploy.startsWith("\n  deploy:\n    needs: test\n")).toBe(true);
  });

  it("ключ не упомянут во фронте и в телефоне", () => {
    const files = [
      "frontend/src/main.ts",
      "frontend/src/run.ts",
      "frontend/src/view.ts",
      "mobile/App.tsx",
      "mobile/src/run.ts",
      "shared/src/client.ts",
    ];
    for (const file of files) {
      const text = fs.readFileSync(path.join(day31, file), "utf8");
      expect(text).not.toContain("DEEPSEEK_API_KEY");
      expect(text).not.toContain("Authorization");
    }
  });
});
