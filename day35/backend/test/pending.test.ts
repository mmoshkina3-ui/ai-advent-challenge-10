import { describe, expect, it } from "vitest";
import { PendingBook } from "../src/pending.js";
import { executeTool } from "../src/tools.js";
import { BriefStore } from "../src/store.js";

describe("подтверждение", () => {
  it("устаревшее подтверждение не записывает бриф", () => {
    let now = 1_000;
    const pending = new PendingBook(undefined, () => now, 1_000);
    const store = new BriefStore();
    const staged = pending.stageCreate({ title: "Рассвет", idea: "портрет" });
    expect(store.list()).toHaveLength(4);
    now = 3_000;
    const decided = pending.decide(staged.actionId, "confirm", store);
    expect(decided).toMatchObject({ ok: false, code: "conflict" });
    expect(store.list()).toHaveLength(4);
  });

  it("изменение неизвестного брифа не создаёт ожидание", async () => {
    const store = new BriefStore();
    const pending = new PendingBook();
    const outcome = await executeTool("update_brief", { id: "brief-missing", lighting: "окно" }, {
      store,
      pending,
      allowStage: true,
    });
    expect(outcome.ok).toBe(false);
    expect(outcome.pending).toBeUndefined();
    expect(outcome.summary).toContain("не найден");
    expect(store.get("b-keramika")?.lighting).toBe("боковой свет из окна");
  });
});