import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const day33 = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repo = path.resolve(day33, "..");

describe("деплой дня 33", () => {
  it("compose поднимает сервис, Prometheus и Grafana на отдельных портах", () => {
    const compose = fs.readFileSync(path.join(day33, "docker-compose.yml"), "utf8");
    expect(compose).toContain("name: day33-assistant");
    expect(compose).toContain("dockerfile: backend/Dockerfile");
    expect(compose).toContain("dockerfile: frontend/Dockerfile");
    expect(compose).toContain("prom/prometheus:v2.55.1");
    expect(compose).toContain("grafana/grafana:11.4.0");
    expect(compose).toContain("--storage.tsdb.retention.time=7d");
    expect(compose).toContain("mem_limit: 256m");
    expect(compose).toContain("${WEB_PORT:-8083}:80");
    expect(compose).toContain("${PROMETHEUS_PORT:-9090}:9090");
    expect(compose).toContain("${GRAFANA_PORT:-3000}:3000");
    expect(compose).toContain("GF_AUTH_ANONYMOUS_ENABLED");
    expect(compose).toContain("GF_ANALYTICS_REPORTING_ENABLED");
    expect(compose).toContain('PORT: "8783"');
    expect(compose.replaceAll("127.0.0.1", "")).not.toMatch(/\d{1,3}(?:\.\d{1,3}){3}/);
    const prometheus = fs.readFileSync(path.join(day33, "monitoring/prometheus/prometheus.yml"), "utf8");
    expect(prometheus).toContain("backend:8783");
    expect(prometheus).toContain("/metrics");
    const dashboard = fs.readFileSync(path.join(day33, "monitoring/grafana/provisioning/dashboards/json/day33.json"), "utf8");
    expect(dashboard).toContain("assistant_requests_total");
    expect(dashboard).toContain("llm_cost_usd_total");
    expect(dashboard).toContain("tool_calls_total");
    expect(dashboard).toContain("errors_total");
    expect(dashboard).toContain("llm_retries_total");
  });

  it("workflow гоняет тесты и деплоит в /opt/day33, не трогая каталог дня 31", () => {
    const workflow = fs.readFileSync(path.join(repo, ".github/workflows/day33.yml"), "utf8");
    const day31 = fs.readFileSync(path.join(repo, ".github/workflows/day31.yml"), "utf8");
    expect(day31).toContain("day31/**");
    expect(workflow).toContain("branches: [main]");
    expect(workflow).toContain("day33/**");
    expect(workflow).toContain("secrets.VPS_HOST");
    expect(workflow).toContain("secrets.VPS_SSH_KEY");
    expect(workflow).toContain("secrets.DEEPSEEK_API_KEY");
    expect(workflow).toContain('WEB_PORT: "8083"');
    expect(workflow).toContain('PROMETHEUS_PORT: "9090"');
    expect(workflow).toContain('GRAFANA_PORT: "3000"');
    expect(workflow).not.toContain("VPS_APP_DIR");
    expect(workflow).not.toContain("secrets.WEB_PORT");
    expect(workflow).not.toContain("/opt/day31");
    const deploy = fs.readFileSync(path.join(day33, "deploy/ci-deploy.sh"), "utf8");
    expect(deploy).toContain('directory = "/opt/day33"');
    expect(deploy).toContain("sudo -n mkdir -p");
    expect(deploy).not.toContain("VPS_APP_DIR");
    const remote = fs.readFileSync(path.join(day33, "deploy/remote-up.sh"), "utf8");
    expect(remote).toContain("docker compose up -d --build");
    expect(remote).toContain("/api/health");
    expect(remote).toContain("/metrics");
    expect(remote).toContain("/-/ready");
    expect(remote).toContain("/api/health");
  });

  it("ключ не упомянут во фронте", () => {
    for (const file of ["frontend/src/main.ts", "frontend/src/monitor-view.ts", "frontend/src/view.ts"]) {
      const text = fs.readFileSync(path.join(day33, file), "utf8");
      expect(text).not.toContain("DEEPSEEK_API_KEY");
      expect(text).not.toContain("Authorization");
    }
  });
});
