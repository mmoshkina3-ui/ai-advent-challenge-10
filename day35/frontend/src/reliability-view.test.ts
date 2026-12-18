// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import { showPanel } from "./monitor-view.js";
import { renderReliability, renderSavings } from "./reliability-view.js";
import { appendExchange } from "./view.js";
import type { AskSuccess } from "@day35/shared";

describe("вкладка надёжности", () => {
  it("показывает кэш, очередь и лимиты и переключает третью вкладку", () => {
    document.body.innerHTML = `<div id="reliability"></div><div id="savings"></div><div id="brief"></div><div id="watch"></div><div id="panel" hidden></div><button id="tab-brief" class="active"></button><button id="tab-watch"></button><button id="tab-reliability"></button>`;
    const node = document.querySelector<HTMLElement>("#reliability");
    const savings = document.querySelector<HTMLElement>("#savings");
    const brief = document.querySelector<HTMLElement>("#brief");
    const watch = document.querySelector<HTMLElement>("#watch");
    const panel = document.querySelector<HTMLElement>("#panel");
    const tabBrief = document.querySelector<HTMLElement>("#tab-brief");
    const tabWatch = document.querySelector<HTMLElement>("#tab-watch");
    const tabReliability = document.querySelector<HTMLElement>("#tab-reliability");
    if (!node || !savings || !brief || !watch || !panel || !tabBrief || !tabWatch || !tabReliability) throw new Error("нет узлов");
    renderReliability(node, {
      profile: "optimized",
      cache: { enabled: true, size: 2, hits: 3, misses: 1, hitRate: 0.75 },
      queue: { depth: 1, inFlight: 2, rejected: 0 },
      limits: { perMinute: 10, perDay: 100, budgetUsdDaily: 1, spendTodayUsd: 0.2, budgetBlocked: 0 },
      circuit: { state: "closed" },
      fault: { mode: "none" },
    });
    renderSavings(savings, {
      live: false,
      note: "Локальная заглушка.",
      baseline: { promptTokens: 1000, costUsd: 0.01 },
      optimized: { promptTokens: 300, costUsd: 0.002, cacheHitRate: 0.4 },
      savings: { promptTokens: 700, costUsd: 0.008 },
    });
    showPanel(brief, watch, tabBrief, tabWatch, "reliability", panel, tabReliability);
    expect(node.textContent).toContain("Попаданий: 3");
    expect(node.textContent).toContain("Очередь: 1");
    expect(node.textContent).toContain("Лимит в минуту: 10");
    expect(savings.textContent).toContain("экономия токенов 700");
    expect(savings.textContent).toContain("локальная заглушка");
    expect(panel.hidden).toBe(false);
    expect(brief.hidden).toBe(true);
    expect(tabReliability.classList.contains("active")).toBe(true);
  });

  it("рисует бейджи кэша, дешёвой модели и резервного режима", () => {
    document.body.innerHTML = `<ol id="transcript"></ol>`;
    const transcript = document.querySelector<HTMLElement>("#transcript");
    if (!transcript) throw new Error("нет списка");
    const base: AskSuccess = {
      ok: true,
      model: "deepseek-flash",
      reply: "Два брифа.",
      channel: "web",
      pending: null,
      tools: [],
      citations: [],
      cached: true,
      modelTier: "cheap",
    };
    appendExchange(transcript, "Сколько?", base);
    appendExchange(transcript, "Свет?", { ...base, cached: false, modelTier: undefined, degraded: true, reply: "Модель недоступна." });
    const badges = transcript.querySelectorAll("[data-field=badges]");
    expect(badges[0]?.textContent).toContain("кэш");
    expect(badges[0]?.textContent).toContain("дешёвая модель");
    expect(badges[1]?.textContent).toContain("резервный режим");
    expect(badges[1]?.textContent).not.toContain("дешёвая модель");
  });
});