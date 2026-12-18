import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { parseShootPlan, type ShootPlan } from "@day35/shared";
import { PendingBook } from "../src/pending.js";
import { createApp } from "../src/server.js";
import { readModelDraft } from "../src/shoot.js";
import { BriefStore } from "../src/store.js";
import { TOOL_NAMES, executeTool } from "../src/tools.js";
import { runTurn } from "../src/agent.js";
import { config, jsonFetch, textReply, toolReply } from "./support.js";

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

describe("режиссёрский план на сервере", () => {
  it("инструмент есть в списке и собирает план по названию", async () => {
    expect(TOOL_NAMES).toContain("generate_shoot_plan");
    const store = new BriefStore();
    const result = await runTurn({
      request: { message: "Собери режиссёрский план и схему света для брифа Керамистка на рассвете", channel: "web" },
      config,
      store,
      pending: new PendingBook(),
      fetchImpl: jsonFetch(() => {
        return replies.shift() ?? textReply("хватит");
      }),
    });
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.body.tools.map((item) => item.name)).toContain("generate_shoot_plan");
    const plan = store.getPlan("b-keramika");
    expect(plan?.degraded).toBe(true);
    expect(parseShootPlan(plan)).toEqual(plan);
  });

  it("без ключа чат всё равно сохраняет план", async () => {
    const { port, store } = await listen("", async () => new Response("нет"));
    const response = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        message: "Собери режиссёрский план и схему света для брифа Керамистка на рассвете",
        channel: "web",
      }),
    });
    const body = await response.json() as { degraded?: boolean; reply?: string; tools?: Array<{ name: string }> };
    expect(response.status).toBe(200);
    expect(body.degraded).toBe(true);
    expect(body.reply).toContain("Керамистка на рассвете");
    expect(body.tools?.[0]?.name).toBe("generate_shoot_plan");
    expect(store.getPlan("b-keramika")?.preset).toBe("original");
  });

  it("модель даёт кадры, а пресет перекрашивает свет", async () => {
    let calls = 0;
    const { port } = await listen(config.apiKey, async () => {
      calls += 1;
      return json(textReply(JSON.stringify(modelPayload())));
    });
    const first = await postPlan(port, "b-keramika", "golden_hour");
    expect(first.plan.degraded).toBe(false);
    expect(first.plan.storyboard.some((shot) => shot.title === "Кадр от модели")).toBe(true);
    expect(first.plan.lightingSetup.sources.find((source) => source.role === "key")?.kelvin).toBe(3400);
    expect(first.cached).toBe(false);
    const again = await postPlan(port, "b-keramika", "golden_hour");
    expect(again.cached).toBe(true);
    expect(calls).toBe(1);
    const cool = await postPlan(port, "b-keramika", "cool_daylight");
    expect(cool.plan.camera.whiteBalanceK).toBeGreaterThan(first.plan.camera.whiteBalanceK);
    expect(cool.plan.storyboard.some((shot) => shot.title === "Кадр от модели")).toBe(true);
    expect(calls).toBe(2);
  });

  it("сломанный JSON модели уходит в резервный план", async () => {
    const { port } = await listen(config.apiKey, async () => json(textReply("это не json")));
    const body = await postPlan(port, "b-keramika", "original");
    expect(body.plan.degraded).toBe(true);
    expect(body.plan.storyboard.some((shot) => shot.title === "Кадр от модели")).toBe(false);
    expect(parseShootPlan(body.plan)).toEqual(body.plan);
  });

  it("отметка Снято живёт в файле между перезапусками", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "day35-plan-"));
    const { port, store } = await listen("", async () => new Response("нет"), dir);
    const created = await postPlan(port, "b-keramika", "dramatic_studio");
    const shotId = created.plan.storyboard[0]?.id ?? "";
    const marked = await fetch(`http://127.0.0.1:${port}/api/briefs/b-keramika/shoot-plan/shots/${shotId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ done: true }),
    });
    expect(marked.status).toBe(200);
    expect(store.getPlan("b-keramika")?.storyboard[0]?.done).toBe(true);
    const reloaded = BriefStore.open(path.join(dir, "briefs.json"));
    expect(reloaded.getPlan("b-keramika")?.storyboard[0]?.done).toBe(true);
    expect(reloaded.getPlan("b-keramika")?.preset).toBe("dramatic_studio");
  });

  it("чужой бриф и плохой пресет не собирают план", async () => {
    const { port } = await listen("", async () => new Response("нет"));
    const missing = await fetch(`http://127.0.0.1:${port}/api/briefs/no-such/shoot-plan`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    expect(missing.status).toBe(404);
    const bad = await fetch(`http://127.0.0.1:${port}/api/briefs/b-keramika/shoot-plan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset: "neon" }),
    });
    expect(bad.status).toBe(400);
  });

  it("черновик модели без схемы отвергается", () => {
    expect(readModelDraft("не объект")).toBeNull();
    expect(readModelDraft(JSON.stringify({ storyboard: [] }))).toBeNull();
  });

  it("лишняя скобка после storyboard читается без повтора", async () => {
    const broken = JSON.stringify(modelPayload(), null, 2).replace(/\n(\s*)"callSheet":/, '\n$1},\n$1"callSheet":');
    expect(() => JSON.parse(broken)).toThrow();
    expect(readModelDraft(broken)?.storyboard[0]?.title).toBe("Кадр от модели");
    expect(readModelDraft(broken)?.vkPromoCaption).toContain("портрет");
    const trimmed = JSON.stringify(modelPayload()).slice(0, -1);
    expect(readModelDraft(trimmed)?.checklist).toContain("Камера");
    let calls = 0;
    const { port } = await listen(config.apiKey, async () => {
      calls += 1;
      return json(textReply(broken));
    });
    const body = await postPlan(port, "b-keramika", "cool_daylight");
    expect(calls).toBe(1);
    expect(body.plan.degraded).toBe(false);
    expect(body.plan.storyboard.some((shot) => shot.title === "Кадр от модели")).toBe(true);
  });

  it("невалидная схема один раз повторяется у модели", async () => {
    let calls = 0;
    const { port } = await listen(config.apiKey, async () => {
      calls += 1;
      const payload = calls === 1 ? { camera: { note: "мало" } } : modelPayload();
      return json(textReply(JSON.stringify(payload)));
    });
    const body = await postPlan(port, "b-keramika", "original");
    expect(calls).toBe(2);
    expect(body.plan.degraded).toBe(false);
    expect(body.plan.storyboard.some((shot) => shot.title === "Кадр от модели")).toBe(true);
  });
});

const replies = [
  toolReply("generate_shoot_plan", { title: "Керамистка на рассвете" }),
  textReply("План на карточке, бриф не менялся."),
];

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function modelPayload(): unknown {
  return {
    camera: { note: "Кадр от модели, тёплый боковой свет." },
    lightingSetup: {
      sources: [
        { role: "key", label: "Солнце модели", tip: "Держите солнце сбоку, не в глаза." },
        { role: "fill", tip: "Отражатель только поднимает тень." },
      ],
    },
    storyboard: [
      { title: "Кадр от модели", framing: "closeup", lensMm: 85, angle: "чуть выше глаз", poseCue: "Взгляд мимо камеры", lightingNote: "Тёплый боковой", durationMin: 9 },
      { title: "Общий от модели", framing: "wide", lensMm: 35, angle: "уровень глаз", poseCue: "Человек в месте", lightingNote: "Источник в кадре", durationMin: 12 },
    ],
    callSheet: {
      checklist: ["Камера", "Отражатель золотой"],
      backupPlan: "Если солнце спрячется, остаёмся у окна и не включаем вспышку в лоб.",
      vkPromoCaption: "Завтра снимем тёплый портрет. Напишите в сообщения группы, если хотите так же.",
    },
  };
}

async function postPlan(port: number, id: string, preset: string): Promise<{ plan: ShootPlan; cached: boolean }> {
  const response = await fetch(`http://127.0.0.1:${port}/api/briefs/${id}/shoot-plan`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preset }),
  });
  expect(response.status).toBe(200);
  return response.json() as Promise<{ plan: ShootPlan; cached: boolean }>;
}

async function listen(apiKey: string, fetchImpl: typeof fetch, monitoringDir = ""): Promise<{ port: number; store: BriefStore }> {
  const { server, store } = createApp({ config: { ...config, apiKey, monitoringDir }, fetchImpl });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("no port");
  return { port: address.port, store };
}
