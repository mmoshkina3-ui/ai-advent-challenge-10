// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import { fallbackShootPlan, type Brief } from "@day35/shared";
import { callSheetHtml, renderDirector, type DirectorState } from "./plan-view.js";

const brief: Brief = {
  id: "b-keramika",
  title: "Керамистка <script>",
  idea: "Портрет керамистки",
  mood: "тёплый",
  people: 1,
  lighting: "боковой свет из окна",
  location: "мастерская",
  status: "ready",
  shots: [
    { title: "Руки в глине", framing: "крупный план" },
    { title: "Лицо у окна", framing: "поясной портрет" },
  ],
};

describe("вкладка режиссёрского плана", () => {
  it("рисует схему, пресеты, раскадровку и прогресс", () => {
    document.body.innerHTML = `<div id="plan"></div>`;
    const root = document.querySelector<HTMLElement>("#plan");
    if (!root) throw new Error("нет узла");
    const plan = fallbackShootPlan(brief, "golden_hour");
    plan.storyboard[0]!.done = true;
    const state: DirectorState = {
      briefs: [brief],
      briefId: brief.id,
      plan,
      selectedId: plan.lightingSetup.sources[0]?.id ?? null,
      busy: false,
      notice: "",
    };
    renderDirector(root, state);
    expect(root.textContent).toContain("Золотой час");
    expect(root.textContent).toContain("85mm");
    expect(root.textContent).toContain("Снято 1 из");
    expect(root.textContent).toContain("3400K");
    expect(root.querySelector("[data-field=tip]")?.textContent).toBeTruthy();
    expect(root.querySelector("[data-field=vk]")?.textContent).toContain("Керамистка");
    expect(root.querySelector("script")).toBeNull();
    expect(root.querySelectorAll("[data-shot]").length).toBe(plan.storyboard.length);
    expect(root.querySelector("[data-lamp]")?.getAttribute("style")).toContain("--color");
    expect(root.textContent).toContain("3D-студия");
    expect(root.textContent).toContain("2D-схема");
    expect(root.textContent).toContain("Неон / Киберпанк");
    expect(root.textContent).toContain("Снятые превью-кадры");
    const note = root.querySelector<HTMLElement>("[data-field=webgl-note]");
    const stage = root.querySelector<HTMLElement>("[data-field=stage]");
    expect(note).toBeTruthy();
    expect(stage).toBeTruthy();
    if (!note?.hidden) {
      expect(note?.textContent).toMatch(/WebGL/);
      expect(stage?.hidden).toBe(false);
    }
  });

  it("печать экранирует название и включает чеклист", () => {
    const plan = fallbackShootPlan(brief, "original");
    const html = callSheetHtml(brief, plan);
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
    expect(html).toContain(plan.callSheet.checklist[0]);
    expect(html).toContain("Вызывной лист");
  });
});
