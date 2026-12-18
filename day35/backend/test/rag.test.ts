import { describe, expect, it } from "vitest";
import { KNOWLEDGE } from "../src/knowledge.js";
import { retrieve } from "../src/rag.js";

describe("справочник", () => {
  it("по оконному свету ставит фрагмент окна первым", () => {
    const hits = retrieve("оконный свет для портрета", KNOWLEDGE, 3);
    expect(hits[0]?.id).toBe("light-window");
    expect(hits[0]?.text).toContain("боковой оконный свет");
  });

  it("по софтбоксу находит предметный свет", () => {
    const hits = retrieve("софтбокс предметная", KNOWLEDGE, 3);
    expect(hits.map((hit) => hit.id)).toContain("light-softbox");
  });

  it("на бессмысленный запрос не подставляет случайный фрагмент", () => {
    expect(retrieve("абракадабра xyzq", KNOWLEDGE, 3)).toEqual([]);
  });
});
