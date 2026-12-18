// @vitest-environment happy-dom
import { describe, expect, it } from "vitest";
import type { AskSuccess, AssistantClient, ConfirmSuccess } from "@day35/shared";
import { bindDecision, runWebAsk, runWebDecision } from "./run.js";
import { appendExchange, renderBriefs, showPending } from "./view.js";

const pending = {
  actionId: "act-1",
  kind: "create_brief" as const,
  summary: "Создать бриф «Рассвет». Запись не сделана.",
  preview: { title: "Рассвет", idea: "портрет у окна" },
};

const success: AskSuccess = {
  ok: true,
  model: "deepseek-flash",
  reply: "Свет сбоку. <script>alert(1)</script>",
  channel: "web",
  pending,
  tools: [{ name: "count_briefs", ok: true, summary: "Количество: 2" }],
  citations: [{ id: "light-window", title: "Свет из окна" }],
};

describe("страница помощника", () => {
  it("рисует ответ текстом и карточку подтверждения", () => {
    document.body.innerHTML = `<ol id="transcript"></ol><section id="pending" hidden><p id="pending-text"></p></section><ul id="briefs"></ul>`;
    const transcript = document.querySelector<HTMLElement>("#transcript");
    const box = document.querySelector<HTMLElement>("#pending");
    const briefs = document.querySelector<HTMLElement>("#briefs");
    if (!transcript || !box || !briefs) throw new Error("нет узлов");
    appendExchange(transcript, "Сколько готовых?", success);
    showPending(box, pending);
    renderBriefs(briefs, [{
      id: "b-keramika",
      title: "Керамистка на рассвете",
      idea: "Портрет",
      mood: "тёплый",
      people: 1,
      lighting: "окно",
      location: "мастерская",
      status: "ready",
      shots: [],
    }]);
    expect(transcript.querySelector("script")).toBeNull();
    expect(transcript.textContent).toContain("Свет сбоку");
    expect(transcript.textContent).toContain("count_briefs");
    expect(transcript.textContent).toContain("light-window");
    expect(box.hidden).toBe(false);
    expect(box.textContent).toContain("Рассвет");
    expect(box.textContent).toContain("не изменится");
    expect(briefs.textContent).toContain("Керамистка на рассвете");
  });

  it("веб шлёт channel web и по кнопке подтверждает тот же actionId", async () => {
    const seen: unknown[] = [];
    const client: AssistantClient = {
      async health() {
        return { ok: true, service: "day35-shoot-plan", model: "deepseek-flash", modelConfigured: true };
      },
      async listBriefs() {
        return { ok: true, briefs: [] };
      },
      async ask(request) {
        seen.push(request);
        return success;
      },
      async confirm(request): Promise<ConfirmSuccess> {
        seen.push(request);
        return { ok: true, decision: request.decision, applied: true, brief: null, message: "записан" };
      },
    };
    const result = await runWebAsk(client, "  Сколько брифов? ", []);
    expect(result.ok).toBe(true);
    const button = document.createElement("button");
    button.textContent = "Подтвердить";
    let actionId: string | null = "act-1";
    bindDecision(button, () => actionId, async (id) => {
      await runWebDecision(client, id, "confirm");
    });
    button.click();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(seen).toEqual([
      { message: "Сколько брифов?", history: [], channel: "web" },
      { actionId: "act-1", decision: "confirm" },
    ]);
  });
});
