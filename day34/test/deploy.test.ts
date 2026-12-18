import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const day34 = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repo = path.resolve(day34, "..");

describe("деплой дня 34", () => {
  it("compose поднимает сервис, Prometheus и Grafana на свободных портах", () => {
    const compose = fs.readFileSync(path.join(day34, "docker-compose.yml"), "utf8");
    expect(compose).toContain("name: day34-resilient");
    expect(compose).toContain("prom/prometheus:v2.55.1");
    expect(compose).toContain("grafana/grafana:11.4.0");
    expect(compose).toContain("--storage.tsdb.retention.time=7d");
    expect(compose).toContain("mem_limit: 192m");
    expect(compose).toContain("mem_limit: 160m");
    expect(compose).toContain("mem_limit: 48m");
    expect(compose).not.toContain("mem_limit: 384m");
    expect(compose).toContain("${WEB_PORT:-8084}:80");
    expect(compose).toContain("${PROMETHEUS_PORT:-9091}:9090");
    expect(compose).toContain("${GRAFANA_PORT:-3001}:3000");
    expect(compose).toContain('PORT: "8784"');
    expect(compose.replaceAll("127.0.0.1", "")).not.toMatch(/\d{1,3}(?:\.\d{1,3}){3}/);
    const prometheus = fs.readFileSync(path.join(day34, "monitoring/prometheus/prometheus.yml"), "utf8");
    expect(prometheus).toContain("backend:8784");
    expect(prometheus).toContain("/metrics");
    const dashboard = fs.readFileSync(path.join(day34, "monitoring/grafana/provisioning/dashboards/json/day34.json"), "utf8");
    expect(dashboard).toContain("День 34. Надёжность и стоимость");
    expect(dashboard).toContain("day34_cache_hits_total");
    expect(dashboard).toContain("day34_queue_depth");
    expect(dashboard).toContain("day34_model_tier_requests_total");
    expect(dashboard).toContain("llm_cost_usd_total");
  });

  it("workflow гоняет тесты и деплоит в /opt/day34, не трогая день 31 и день 33", () => {
    const workflow = fs.readFileSync(path.join(repo, ".github/workflows/day34.yml"), "utf8");
    const day31 = fs.readFileSync(path.join(repo, ".github/workflows/day31.yml"), "utf8");
    const day33 = fs.readFileSync(path.join(repo, ".github/workflows/day33.yml"), "utf8");
    expect(day31).toContain("day31/**");
    expect(day31).not.toContain("day34");
    expect(day33).toContain("/opt/day33");
    expect(day33).not.toContain("day34");
    expect(workflow).toContain("branches: [main]");
    expect(workflow).toContain("day34/**");
    expect(workflow).toContain("secrets.VPS_HOST");
    expect(workflow).toContain("secrets.VPS_SSH_KEY");
    expect(workflow).toContain("secrets.DEEPSEEK_API_KEY");
    expect(workflow).toContain('WEB_PORT: "8084"');
    expect(workflow).toContain('PROMETHEUS_PORT: "9091"');
    expect(workflow).toContain('GRAFANA_PORT: "3001"');
    expect(workflow).toContain('sudo -n mkdir -p /opt/day34 && sudo -n chown "$USER" /opt/day34');
    expect(workflow).not.toContain("VPS_APP_DIR");
    expect(workflow).not.toContain("secrets.WEB_PORT");
    expect(workflow).not.toContain("/opt/day31");
    expect(workflow).not.toContain("/opt/day33");
    const deploy = fs.readFileSync(path.join(day34, "deploy/ci-deploy.sh"), "utf8");
    expect(deploy).toContain('directory = "/opt/day34"');
    expect(deploy).toContain('sudo -n mkdir -p /opt/day34 && sudo -n chown "$USER" /opt/day34');
    expect(deploy).not.toContain("VPS_APP_DIR");
    const remote = fs.readFileSync(path.join(day34, "deploy/remote-up.sh"), "utf8");
    expect(remote).toContain("docker compose up -d --build");
    expect(remote).toContain("/api/health");
    expect(remote).toContain("/metrics");
    expect(remote).toContain("/-/ready");
  });

  it("ключ не упомянут во фронте", () => {
    for (const file of ["frontend/src/main.ts", "frontend/src/monitor-view.ts", "frontend/src/view.ts", "frontend/src/reliability-view.ts"]) {
      const text = fs.readFileSync(path.join(day34, file), "utf8");
      expect(text).not.toContain("DEEPSEEK_API_KEY");
      expect(text).not.toContain("Authorization");
    }
  });
});
