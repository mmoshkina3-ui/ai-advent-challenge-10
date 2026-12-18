import http from "node:http";
import { afterEach, describe, expect, it } from "vitest";
import { createApp } from "../src/server.js";
import { config, secret, textReply, toolReply } from "./support.js";

const servers: http.Server[] = [];

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => new Promise<void>((resolve) => server.close(() => resolve()))));
});

describe("HTTP помощника", () => {
  it("здоровье не содержит ключ, список брифов открывается без модели", async () => {
    const port = await listen();
    const health = await fetch(`http://127.0.0.1:${port}/api/health`);
    const healthText = await health.text();
    expect(healthText).not.toContain(secret);
    expect(JSON.parse(healthText)).toMatchObject({ ok: true, service: "day35-shoot-plan", modelConfigured: true });
    const list = await fetch(`http://127.0.0.1:${port}/api/briefs`);
    const briefs = await list.json() as { briefs: unknown[] };
    expect(briefs.briefs).toHaveLength(4);
  });

  it("прямая запись брифа закрыта, пустое сообщение не зовёт модель", async () => {
    let called = false;
    const port = await listen(async () => {
      called = true;
      return new Response("нет");
    });
    const missing = await fetch(`http://127.0.0.1:${port}/api/briefs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: "чужой" }),
    });
    expect(missing.status).toBe(404);
    const empty = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "  ", channel: "web" }),
    });
    expect(empty.status).toBe(400);
    expect(called).toBe(false);
    const broken = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{",
    });
    expect(broken.status).toBe(400);
  });

  it("без ключа помощник отвечает резервным текстом и не зовёт модель", async () => {
    let called = false;
    const port = await listen(async () => {
      called = true;
      return new Response("нет");
    }, "");
    const response = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "привет", channel: "web" }),
    });
    expect(response.status).toBe(200);
    expect(called).toBe(false);
    const body = await response.json() as { degraded?: boolean; reply?: string };
    expect(body.degraded).toBe(true);
    expect(body.reply).toContain("недоступна");
  });

  it("подтверждение применяет заранее подготовленный бриф и игнорирует чужое название", async () => {
    const replies = [
      toolReply("create_brief", { title: "Рассвет в мастерской", idea: "портрет у окна" }),
      textReply("Запись не сделана, нужно подтверждение."),
    ];
    let step = 0;
    const { port, store } = await listenApp(async () => new Response(JSON.stringify(replies[step++] ?? textReply("хватит")), { status: 200 }));
    const asked = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "Создай бриф", channel: "web" }),
    });
    const askBody = await asked.json() as { pending: { actionId: string } };
    expect(store.list()).toHaveLength(4);
    const confirmed = await fetch(`http://127.0.0.1:${port}/api/assistant/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actionId: askBody.pending.actionId, decision: "confirm", title: "Чужое название" }),
    });
    expect(confirmed.status).toBe(200);
    const titles = store.list().map((item) => item.title);
    expect(titles).toContain("Рассвет в мастерской");
    expect(titles).not.toContain("Чужое название");
    const again = await fetch(`http://127.0.0.1:${port}/api/assistant/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actionId: askBody.pending.actionId, decision: "confirm" }),
    });
    expect(again.status).toBe(409);
    expect(store.list()).toHaveLength(5);
  });

  it("отмена не меняет список", async () => {
    const replies = [
      toolReply("update_brief", { id: "b-cup", status: "ready" }),
      textReply("Могу перевести в ready. Запись не сделана."),
    ];
    let step = 0;
    const { port, store } = await listenApp(async () => new Response(JSON.stringify(replies[step++] ?? textReply("хватит")), { status: 200 }));
    const asked = await fetch(`http://127.0.0.1:${port}/api/assistant`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: "Сделай чашку готовой", channel: "mobile" }),
    });
    const askBody = await asked.json() as { pending: { actionId: string }; channel: string };
    expect(askBody.channel).toBe("mobile");
    const rejected = await fetch(`http://127.0.0.1:${port}/api/assistant/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ actionId: askBody.pending.actionId, decision: "reject" }),
    });
    expect(rejected.status).toBe(200);
    expect(store.get("b-cup")?.status).toBe("draft");
    expect(store.list()).toHaveLength(4);
  });
});

async function listen(fetchImpl?: typeof fetch, apiKey = secret): Promise<number> {
  const app = await listenApp(fetchImpl, apiKey);
  return app.port;
}

async function listenApp(fetchImpl?: typeof fetch, apiKey = secret): Promise<{ port: number; store: ReturnType<typeof createApp>["store"] }> {
  const { server, store } = createApp({ config: { ...config, apiKey }, fetchImpl });
  servers.push(server);
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  const address = server.address();
  if (!address || typeof address === "string") throw new Error("no port");
  return { port: address.port, store };
}
