// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import type { BriefClient, BriefSuccess } from "@day31/shared";
import { runSubmit } from "./run.js";

const success: BriefSuccess = {
  ok: true,
  model: "deepseek-flash",
  plan: {
    summary: "Тихий портрет.",
    lighting: "Окно слева, <script>alert(1)</script>",
    location: "Мастерская.",
    shots: [
      { title: "<img src=x>", framing: "Крупно", note: "Глина" },
      { title: "Лицо", framing: "Поясной", note: "Взгляд" },
      { title: "Комната", framing: "Общий", note: "Окно" },
    ],
  },
};

function mount(): HTMLElement {
  document.body.innerHTML = `
    <section id="result" hidden>
      <p data-field="summary"></p>
      <p data-field="lighting"></p>
      <p data-field="location"></p>
      <p data-field="model"></p>
      <ol data-field="shots"></ol>
    </section>`;
  const node = document.querySelector<HTMLElement>("#result");
  if (!node) throw new Error("нет секции");
  return node;
}

describe("страница брифа", () => {
  it("показывает свет, локацию и кадры текстом, не HTML", async () => {
    const view = mount();
    const client: BriefClient = {
      async health() {
        return { ok: true, service: "day31-brief", model: "deepseek-flash", modelConfigured: true };
      },
      async createBrief() {
        return success;
      },
    };
    let status = "";
    await runSubmit({
      client,
      view,
      form: { idea: "портрет", mood: "", people: "" },
      setStatus: (text) => {
        status = text;
      },
    });
    expect(status).toBe("");
    expect(view.hidden).toBe(false);
    expect(view.querySelector('[data-field="lighting"]')?.textContent).toBe(success.plan.lighting);
    expect(view.querySelector("script")).toBeNull();
    expect(view.querySelector("img")).toBeNull();
    expect(view.querySelectorAll("li")).toHaveLength(3);
    expect(view.querySelector('[data-field="location"]')?.textContent).toBe("Мастерская.");
    expect(view.querySelector('[data-field="model"]')?.textContent).toBe("deepseek-flash");
  });

  it("пустую идею показывает ошибкой и не рисует лист", async () => {
    const view = mount();
    let called = false;
    const client: BriefClient = {
      async health() {
        return { ok: true, service: "day31-brief", model: "deepseek-flash", modelConfigured: false };
      },
      async createBrief() {
        called = true;
        return success;
      },
    };
    let status = "";
    await runSubmit({
      client,
      view,
      form: { idea: "" },
      setStatus: (text) => {
        status = text;
      },
    });
    expect(called).toBe(false);
    expect(status).toBe("Опишите идею съёмки");
    expect(view.hidden).toBe(true);
  });
});
