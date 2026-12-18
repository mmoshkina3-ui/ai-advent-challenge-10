// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import { renderAlerts, renderAnswer, renderFault, renderSummary, showPanel } from "./monitor-view.js";

describe("вкладка мониторинга", () => {
  it("показывает сводку, алерт, ответ наблюдателя и режим поломки", () => {
    document.body.innerHTML = `<div id="summary"></div><div id="alerts"></div><div id="answer"></div><p id="fault"></p><div id="brief"></div><div id="watch" hidden></div><button id="tab-brief" class="active"></button><button id="tab-watch"></button>`;
    const summary = document.querySelector<HTMLElement>("#summary");
    const alerts = document.querySelector<HTMLElement>("#alerts");
    const answer = document.querySelector<HTMLElement>("#answer");
    const fault = document.querySelector<HTMLElement>("#fault");
    const brief = document.querySelector<HTMLElement>("#brief");
    const watch = document.querySelector<HTMLElement>("#watch");
    const tabBrief = document.querySelector<HTMLElement>("#tab-brief");
    const tabWatch = document.querySelector<HTMLElement>("#tab-watch");
    if (!summary || !alerts || !answer || !fault || !brief || !watch || !tabBrief || !tabWatch) throw new Error("нет узлов");
    renderSummary(summary, {
      requests: 4,
      errorRequests: 3,
      errorRate: 0.75,
      retries: 6,
      costUsd: 0.00028,
      totalTokens: 1500,
      latencyMs: { p95: 40, max: 80 },
      fault: { mode: "llm_error", latencyMs: 0 },
      errors: { llm_error: 9, llm_timeout: 0, tool_error: 0, http_error: 0 },
    });
    renderAlerts(alerts, [{ severity: "urgent", message: "Доля ошибок 75.0%" }]);
    renderAnswer(answer, "Включена поломка llm_error. С ошибкой: 3.", [{ name: "query_prometheus", ok: true }]);
    renderFault(fault, { mode: "llm_error", latencyMs: 0 });
    showPanel(brief, watch, tabBrief, tabWatch, "watch");
    expect(summary.textContent).toContain("С ошибкой: 3");
    expect(summary.textContent).toContain("Расход USD: 0.00028");
    expect(alerts.textContent).toContain("Доля ошибок 75.0%");
    expect(answer.textContent).toContain("query_prometheus");
    expect(answer.textContent).not.toContain("999999");
    expect(fault.textContent).toContain("llm_error");
    expect(brief.hidden).toBe(true);
    expect(watch.hidden).toBe(false);
  });
});
