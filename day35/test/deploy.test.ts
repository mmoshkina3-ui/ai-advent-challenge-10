import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const day35 = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repo = path.resolve(day35, "..");

describe("сборка дня 35", () => {
  it("compose не занимает порты дней 31, 33 и 34", () => {
    const compose = fs.readFileSync(path.join(day35, "docker-compose.yml"), "utf8");
    expect(compose).toContain("name: day35-shoot-plan");
    expect(compose).toContain("${WEB_PORT:-8085}:80");
    expect(compose).toContain("${PROMETHEUS_PORT:-9092}:9090");
    expect(compose).toContain("${GRAFANA_PORT:-3002}:3000");
    expect(compose).toContain('PORT: "8785"');
    expect(compose).not.toContain("8084");
    expect(compose).not.toContain("8083");
    const prometheus = fs.readFileSync(path.join(day35, "monitoring/prometheus/prometheus.yml"), "utf8");
    expect(prometheus).toContain("backend:8785");
    const dashboard = fs.readFileSync(path.join(day35, "monitoring/grafana/provisioning/dashboards/json/day35.json"), "utf8");
    expect(dashboard).toContain("День 35");
    expect(dashboard).toContain("day35_cache_hits_total");
  });

  it("workflow гоняет тесты и сборку и не выкладывает день на VPS", () => {
    const workflow = fs.readFileSync(path.join(repo, ".github/workflows/day35.yml"), "utf8");
    const day31 = fs.readFileSync(path.join(repo, ".github/workflows/day31.yml"), "utf8");
    const day33 = fs.readFileSync(path.join(repo, ".github/workflows/day33.yml"), "utf8");
    const day34 = fs.readFileSync(path.join(repo, ".github/workflows/day34.yml"), "utf8");
    expect(workflow).toContain("branches: [main]");
    expect(workflow).toContain("day35/**");
    expect(workflow).toContain("npm test");
    expect(workflow).toContain("npm run build");
    expect(workflow).not.toContain("VPS_HOST");
    expect(workflow).not.toContain("/opt/day35");
    expect(day31).not.toContain("day35");
    expect(day33).not.toContain("day35");
    expect(day34).not.toContain("day35");
  });

  it("ключ не упомянут во фронте", () => {
    for (const file of ["frontend/src/main.ts", "frontend/src/plan-view.ts", "frontend/src/view.ts"]) {
      const text = fs.readFileSync(path.join(day35, file), "utf8");
      expect(text).not.toContain("DEEPSEEK_API_KEY");
      expect(text).not.toContain("Authorization");
    }
  });
});
