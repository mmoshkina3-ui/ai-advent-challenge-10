import { describe, expect, it } from "vitest";
import { briefRequestFromForm, parseBriefRequest, parsePlanJson } from "../src/brief.js";

const plan = {
  summary: "Тихий портрет в мастерской.",
  lighting: "Окно слева, без вспышки в лицо.",
  location: "Мастерская с кругом у окна.",
  shots: [
    { title: "Руки", framing: "Крупно сверху", note: "Глина на пальцах" },
    { title: "Лицо", framing: "Поясной портрет", note: "Взгляд в сторону круга" },
    { title: "Комната", framing: "Общий план", note: "Видно окно и круг" },
    { title: "Край", framing: "Макро чашки", note: "След пальца" },
  ],
};

describe("parseBriefRequest", () => {
  it("принимает идею и отбрасывает пустое настроение", () => {
    const parsed = parseBriefRequest({ idea: "  портрет у окна  ", mood: "   ", people: 1 });
    expect(parsed).toEqual({ ok: true, request: { idea: "портрет у окна", people: 1 } });
  });

  it("пустое idea отклоняет", () => {
    expect(parseBriefRequest({ idea: "  " })).toMatchObject({ ok: false, code: "validation", error: "Опишите идею съёмки" });
  });

  it("число людей строкой и границей 30", () => {
    expect(parseBriefRequest({ idea: "съёмка", people: "0" })).toMatchObject({ ok: true, request: { people: 0 } });
    expect(parseBriefRequest({ idea: "съёмка", people: "30" })).toMatchObject({ ok: true, request: { people: 30 } });
    expect(parseBriefRequest({ idea: "съёмка", people: "31" })).toMatchObject({ ok: false, code: "validation" });
    expect(parseBriefRequest({ idea: "съёмка", people: "2.5" })).toMatchObject({ ok: false });
    expect(parseBriefRequest({ idea: "съёмка", people: -1 })).toMatchObject({ ok: false });
  });
});

describe("briefRequestFromForm", () => {
  it("собирает ту же форму, что у сайта и телефона", () => {
    const parsed = briefRequestFromForm({ idea: "съёмка", mood: "тихий", people: "2" });
    expect(parsed).toEqual({ ok: true, request: { idea: "съёмка", mood: "тихий", people: 2 } });
  });
});

describe("parsePlanJson", () => {
  it("читает JSON и снимает ограду markdown", () => {
    const raw = "```json\n" + JSON.stringify(plan) + "\n```";
    const parsed = parsePlanJson(raw);
    expect(parsed.ok).toBe(true);
    if (parsed.ok) expect(parsed.plan.shots).toHaveLength(4);
  });

  it("отклоняет короткий список и пропущенный свет", () => {
    expect(parsePlanJson(JSON.stringify({ ...plan, shots: plan.shots.slice(0, 2) })).ok).toBe(false);
    const { lighting: _lighting, ...rest } = plan;
    expect(parsePlanJson(JSON.stringify(rest)).ok).toBe(false);
  });

  it("не принимает кадр без заметки", () => {
    const broken = {
      ...plan,
      shots: plan.shots.map((shot, index) => (index === 0 ? { title: shot.title, framing: shot.framing } : shot)),
    };
    const parsed = parsePlanJson(JSON.stringify(broken));
    expect(parsed.ok).toBe(false);
  });
});
