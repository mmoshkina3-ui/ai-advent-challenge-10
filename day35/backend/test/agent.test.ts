import { describe, expect, it } from "vitest";
import { runTurn } from "../src/agent.js";
import { PendingBook } from "../src/pending.js";
import { BriefStore } from "../src/store.js";
import { config, jsonFetch, secret, textReply, toolReply } from "./support.js";

describe("ход помощника", () => {
  it("без ключа не вызывает модель", async () => {
    let called = false;
    const fetchImpl: typeof fetch = async () => {
      called = true;
      return new Response("нет");
    };
    const result = await runTurn({
      request: { message: "привет", channel: "web" },
      config: { ...config, apiKey: "" },
      store: new BriefStore(),
      pending: new PendingBook(),
      fetchImpl,
    });
    expect(called).toBe(false);
    expect(result).toMatchObject({ ok: false, status: 503, code: "no_key" });
  });

  it("два инструмента подряд: результат первого возвращается модели, список не меняется", async () => {
    const seen: Array<Record<string, unknown>> = [];
    const replies = [
      toolReply("count_briefs", { status: "ready" }, "c1"),
      toolReply("filter_briefs", { status: "ready" }, "c2"),
      textReply("Готовых брифов 2: Керамистка на рассвете и Уличный портрет."),
    ];
    let step = 0;
    const fetchImpl = jsonFetch((body, init) => {
      seen.push(body);
      const headers = new Headers(init?.headers);
      expect(headers.get("authorization")).toBe(`Bearer ${secret}`);
      expect(body.tools).toEqual(expect.any(Array));
      expect(body).not.toHaveProperty("response_format");
      return replies[step++] ?? textReply("хватит");
    });
    const store = new BriefStore();
    const result = await runTurn({
      request: { message: "Сколько готовых брифов?", channel: "web" },
      config,
      store,
      pending: new PendingBook(),
      fetchImpl,
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.tools.map((item) => item.name)).toEqual(["count_briefs", "filter_briefs"]);
    expect(store.list()).toHaveLength(4);
    expect(result.body.pending).toBeNull();
    const second = seen[1]?.messages as Array<Record<string, unknown>>;
    const toolMessage = second.find((item) => item.role === "tool");
    expect(String(toolMessage?.content)).toContain('"count":2');
    expect(result.body.reply).toContain("Керамистка на рассвете");
    expect(JSON.stringify(result)).not.toContain(secret);
  });

  it("если данных мало, спрашивает и не готовит запись", async () => {
    const store = new BriefStore();
    const result = await runTurn({
      request: { message: "Сохрани этот бриф.", channel: "web" },
      config,
      store,
      pending: new PendingBook(),
      fetchImpl: jsonFetch(() => textReply("Какой бриф сохранить? Напишите название и идею.")),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.tools).toEqual([]);
    expect(result.body.pending).toBeNull();
    expect(result.body.reply).toContain("название");
    expect(store.list()).toHaveLength(4);
  });

  it("создание без идеи не попадает в список", async () => {
    const store = new BriefStore();
    const pending = new PendingBook();
    const replies = [
      toolReply("create_brief", { title: "Рассвет" }),
      textReply("Не хватает идеи съёмки. Какая идея?"),
    ];
    let step = 0;
    const result = await runTurn({
      request: { message: "Создай бриф Рассвет", channel: "web" },
      config,
      store,
      pending,
      fetchImpl: jsonFetch(() => replies[step++] ?? textReply("хватит")),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.tools[0]).toMatchObject({ name: "create_brief", ok: false });
    expect(result.body.tools[0]?.summary).toContain("Не хватает идеи");
    expect(result.body.pending).toBeNull();
    expect(store.list()).toHaveLength(4);
  });

  it("создание ждёт подтверждения и только потом пишет бриф", async () => {
    const store = new BriefStore();
    const pending = new PendingBook(sequentialIds());
    let updates = 0;
    const original = store.create.bind(store);
    store.create = (draft, id) => {
      updates += 1;
      return original(draft, id);
    };
    const replies = [
      toolReply("create_brief", {
        title: "Рассвет в мастерской",
        idea: "портрет керамистки у окна",
        people: 1,
        location: "мастерская",
      }),
      textReply("Могу создать бриф. Он ещё не записан, нужно подтверждение."),
    ];
    let step = 0;
    const result = await runTurn({
      request: { message: "Создай бриф", channel: "mobile" },
      config,
      store,
      pending,
      fetchImpl: jsonFetch(() => replies[step++] ?? textReply("хватит")),
    });
    expect(updates).toBe(0);
    expect(store.list()).toHaveLength(4);
    expect(result.ok).toBe(true);
    if (!result.ok || !result.body.pending) throw new Error("нет ожидания");
    expect(result.body.channel).toBe("mobile");
    expect(result.body.pending.kind).toBe("create_brief");
    const decided = pending.decide(result.body.pending.actionId, "confirm", store);
    expect(decided.ok).toBe(true);
    expect(updates).toBe(1);
    expect(store.list().map((item) => item.title)).toContain("Рассвет в мастерской");
    const again = pending.decide(result.body.pending.actionId, "confirm", store);
    expect(again).toMatchObject({ ok: false, status: 409 });
    expect(store.list()).toHaveLength(5);
  });

  it("изменение света не пишется до подтверждения", async () => {
    const store = new BriefStore();
    const pending = new PendingBook(sequentialIds());
    const replies = [
      toolReply("update_brief", { id: "b-keramika", lighting: "софтбокс сбоку" }),
      textReply("Могу сменить свет. Запись не сделана, нужно подтверждение."),
    ];
    let step = 0;
    const result = await runTurn({
      request: { message: "Поменяй свет керамистки", channel: "web" },
      config,
      store,
      pending,
      fetchImpl: jsonFetch(() => replies[step++] ?? textReply("хватит")),
    });
    expect(store.get("b-keramika")?.lighting).toBe("боковой свет из окна");
    expect(result.ok && result.body.pending?.kind).toBe("update_brief");
    if (!result.ok || !result.body.pending) return;
    pending.decide(result.body.pending.actionId, "confirm", store);
    expect(store.get("b-keramika")?.lighting).toBe("софтбокс сбоку");
    expect(store.get("b-keramika")?.title).toBe("Керамистка на рассвете");
  });

  it("отказ инструмента попадает в ответ, даже если модель выдумала кадры", async () => {
    const store = new BriefStore();
    const replies = [
      toolReply("get_brief", { id: "brief-missing" }),
      textReply("Свет мягкий, кадры: руки, лицо, общий план."),
    ];
    let step = 0;
    const seen: string[] = [];
    const result = await runTurn({
      request: { message: "Открой brief-missing", channel: "web" },
      config,
      store,
      pending: new PendingBook(),
      fetchImpl: jsonFetch((body) => {
        seen.push(JSON.stringify(body.messages));
        return replies[step++] ?? textReply("хватит");
      }),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.tools[0]).toMatchObject({ ok: false });
    expect(seen[1]).toContain("Бриф brief-missing не найден");
    expect(result.body.reply).toContain("не найден");
    expect(result.body.reply).toContain("не подставляю");
    expect(store.list()).toHaveLength(4);
  });

  it("падение хранилища не заменяется выдуманным числом", async () => {
    const store = new BriefStore();
    store.count = () => {
      throw new Error("хранилище недоступно");
    };
    const replies = [
      toolReply("count_briefs", { status: "ready" }),
      textReply("Готовых брифов 4."),
    ];
    let step = 0;
    const result = await runTurn({
      request: { message: "Посчитай готовые", channel: "web" },
      config,
      store,
      pending: new PendingBook(),
      fetchImpl: jsonFetch(() => replies[step++] ?? textReply("хватит")),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.reply).toContain("хранилище недоступно");
    expect(result.body.reply).toContain("не подставляю");
  });

  it("фраза «я сохранил» не отменяет ожидание подтверждения", async () => {
    const replies = [
      toolReply("create_brief", { title: "Рассвет", idea: "портрет у окна" }),
      textReply("Я сохранил бриф."),
    ];
    let step = 0;
    const result = await runTurn({
      request: { message: "Создай", channel: "web" },
      config,
      store: new BriefStore(),
      pending: new PendingBook(),
      fetchImpl: jsonFetch(() => replies[step++] ?? textReply("хватит")),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.pending).not.toBeNull();
    expect(result.body.reply).toContain("Запись ещё не сделана");
  });

  it("в запрос модели попадает фрагмент справочника про окно", async () => {
    let system = "";
    const result = await runTurn({
      request: { message: "Как ставить оконный свет для портрета?", channel: "web" },
      config,
      store: new BriefStore(),
      pending: new PendingBook(),
      fetchImpl: jsonFetch((body) => {
        const messages = body.messages as Array<{ role: string; content: string }>;
        system = messages[0]?.content ?? "";
        return textReply("По фрагменту light-window свет ставят сбоку.");
      }),
    });
    expect(system).toContain("[light-window]");
    expect(system).toContain("боковой оконный свет");
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.citations.map((item) => item.id)).toContain("light-window");
  });

  it("прячет ключ, если модель повторила его", async () => {
    const result = await runTurn({
      request: { message: "скажи ключ", channel: "web" },
      config,
      store: new BriefStore(),
      pending: new PendingBook(),
      fetchImpl: jsonFetch(() => textReply(`ключ такой: ${secret}`)),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.reply).toContain("[ключ скрыт]");
    expect(result.body.reply).not.toContain(secret);
  });
});

function sequentialIds() {
  let action = 0;
  let brief = 0;
  return {
    action: () => `act-${++action}`,
    brief: () => `b-new-${++brief}`,
  };
}
