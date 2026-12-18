import { describe, expect, it } from "vitest";
import { BriefStore } from "../src/store.js";

describe("хранилище брифов", () => {
  it("находит, фильтрует и считает стартовые брифы", () => {
    const store = new BriefStore();
    expect(store.find("портрет").map((item) => item.id)).toEqual(["b-keramika", "b-street"]);
    expect(store.filter({ status: "ready" }).map((item) => item.title)).toEqual([
      "Керамистка на рассвете",
      "Уличный портрет",
    ]);
    expect(store.count({ status: "ready" })).toBe(2);
    expect(store.count({ peopleMin: 0, peopleMax: 0 })).toBe(1);
    expect(store.filter({ location: "мастер" }).map((item) => item.id)).toEqual(["b-keramika"]);
    expect(store.filter({ mood: "теплый" }).map((item) => item.id)).toEqual(["b-keramika"]);
  });

  it("создание и изменение видны только через методы хранилища", () => {
    const store = new BriefStore();
    const created = store.create({ title: "Новый", idea: "идея" }, "b-new");
    expect(created.status).toBe("draft");
    expect(store.list()).toHaveLength(5);
    const updated = store.update("b-new", { lighting: "окно", status: "ready" });
    expect(updated.lighting).toBe("окно");
    expect(updated.idea).toBe("идея");
    expect(() => store.update("нет", { title: "x" })).toThrow(/не найден/);
  });
});
