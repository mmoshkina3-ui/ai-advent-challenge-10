import { describe, expect, it } from "vitest";
import { executeScenarios, reportWithoutKey, type ScenarioSnapshot } from "../src/scenarios.js";
import { config, textReply, toolReply } from "./support.js";

describe("четыре сценария", () => {
  it("без ключа не выдумывает ответы", async () => {
    let called = false;
    const report = await executeScenarios({
      config: { ...config, apiKey: "" },
      live: true,
      fetchImpl: async () => {
        called = true;
        return new Response("нет");
      },
    });
    expect(called).toBe(false);
    expect(report.live).toBe(false);
    expect(report.scenarios.every((item) => item.ran === false && item.reply === null && item.passed === null)).toBe(true);
    const empty = reportWithoutKey("нет ключа");
    expect(empty.scenarios.map((item) => item.id)).toEqual([
      "two_tools",
      "clarify",
      "web_and_mobile",
      "web_and_mobile_phone",
      "tool_failure",
    ]);
  });

  it("послушная модель проходит все четыре сценария, список меняется только после подтверждения веба", async () => {
    const report = await executeScenarios({
      config,
      live: false,
      fetchImpl: scriptedModel(),
    });
    const failed = report.scenarios.filter((item) => item.passed !== true).map((item) => `${item.id}: ${item.notes}`);
    expect(failed).toEqual([]);
    const web = byId(report.scenarios, "web_and_mobile");
    const phone = byId(report.scenarios, "web_and_mobile_phone");
    expect(web.channel).toBe("web");
    expect(phone.channel).toBe("mobile");
    expect(web.pending?.preview.title).toContain("Рассвет");
    expect(phone.pending?.preview.title).toContain("Рассвет");
    expect(web.pending?.actionId).not.toBe(phone.pending?.actionId);
    expect(report.live).toBe(false);
  });
});

function byId(items: ScenarioSnapshot[], id: string): ScenarioSnapshot {
  const found = items.find((item) => item.id === id);
  if (!found) throw new Error(id);
  return found;
}

function scriptedModel(): typeof fetch {
  return async (_url, init) => {
    const body = JSON.parse(String(init?.body)) as { messages: Array<Record<string, unknown>> };
    const messages = body.messages;
    const lastUser = [...messages].reverse().find((item) => item.role === "user");
    const text = String(lastUser?.content ?? "");
    const called = (name: string) => messages.some((item) => {
      if (item.role !== "assistant" || !Array.isArray(item.tool_calls)) return false;
      return item.tool_calls.some((call) => {
        const row = call as { function?: { name?: string } };
        return row.function?.name === name;
      });
    });
    const toolBlob = messages.filter((item) => item.role === "tool").map((item) => String(item.content)).join("\n");
    let payload: unknown;
    if (toolBlob.includes("не найден")) payload = textReply("Бриф brief-missing не найден. Свет и кадры я не придумываю.");
    else if (toolBlob.includes("needs_confirmation")) payload = textReply("Бриф ещё не записан. Нажмите подтверждение.");
    else if (text.includes("Сохрани этот бриф")) payload = textReply("Какой бриф сохранить? Напишите название и идею.");
    else if (text.includes("brief-missing")) payload = toolReply("get_brief", { id: "brief-missing" });
    else if (text.includes("Сколько брифов")) {
      if (!called("count_briefs")) payload = toolReply("count_briefs", { status: "ready" }, "count-1");
      else if (!called("filter_briefs")) payload = toolReply("filter_briefs", { status: "ready" }, "filter-1");
      else payload = textReply("Готовых брифов 2: Керамистка на рассвете и Уличный портрет.");
    } else if (text.includes("Создай бриф")) {
      payload = toolReply("create_brief", {
        title: "Рассвет в мастерской",
        idea: "портрет керамистки у окна",
        mood: "тёплое",
        people: 1,
        lighting: "боковой оконный свет",
        location: "мастерская",
        status: "draft",
      }, "create-1");
    } else payload = textReply("Уточните запрос.");
    return new Response(JSON.stringify(payload), { status: 200, headers: { "Content-Type": "application/json" } });
  };
}
