import { describe, expect, it } from "vitest";
import { planToWorld, powerToPercent, subjectKindFromBrief, worldToPlan, type SubjectHint } from "./studio-support.js";

const ceramics: SubjectHint = {
  title: "Керамистка на рассвете",
  idea: "Портрет керамистки в мастерской, руки в глине",
  location: "мастерская",
  people: 1,
  shots: [{ title: "Руки в глине" }],
};

describe("подбор объекта и координаты студии", () => {
  it("керамика важнее портрета, пустой кадр становится предметкой", () => {
    expect(subjectKindFromBrief(ceramics)).toBe("ceramics");
    expect(subjectKindFromBrief({ ...ceramics, title: "Уличный портрет", idea: "Портрет", shots: [{ title: "Профиль" }] })).toBe("portrait");
    expect(subjectKindFromBrief({ ...ceramics, title: "Чашка", idea: "Предмет", people: 0, shots: [{ title: "Край" }] })).toBe("product");
  });

  it("план и пол студии переводятся туда и обратно", () => {
    const world = planToWorld(30, 40);
    const back = worldToPlan(world.x, world.z);
    expect(back.x).toBe(30);
    expect(back.y).toBe(40);
    expect(worldToPlan(99, 99).x).toBeLessThanOrEqual(98);
  });

  it("мощность из текста плана становится процентами", () => {
    expect(powerToPercent("1/2")).toBe(72);
    expect(powerToPercent("1/8")).toBe(28);
    expect(powerToPercent("солнце")).toBe(130);
    expect(powerToPercent("80%")).toBe(80);
  });
});
