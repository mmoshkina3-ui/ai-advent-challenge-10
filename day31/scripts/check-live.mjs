import { createBriefClient, submitBrief } from "../shared/dist/index.js";

const base = process.env.BASE_URL || "http://127.0.0.1:8781";
const idea = process.env.BRIEF_IDEA || "Портрет керамистки в мастерской на рассвете, руки в глине.";
const mood = "тёплый, тихий";
const client = createBriefClient({ baseUrl: base });
const health = await client.health();
const viaShared = await submitBrief(client, { idea, mood, people: "1" });

const direct = await fetch(`${base.replace(/\/$/, "")}/api/briefs`, {
  method: "POST",
  headers: { "Content-Type": "application/json", Accept: "application/json" },
  body: JSON.stringify({ idea, mood, people: 1 }),
});
const viaHttp = await direct.json();

const report = {
  baseUrl: base,
  health,
  sharedClient: viaShared,
  directHttp: { status: direct.status, body: viaHttp },
};
const text = JSON.stringify(report, null, 2);
if (process.env.DEEPSEEK_API_KEY && text.includes(process.env.DEEPSEEK_API_KEY)) {
  console.error("Ответ содержит ключ, файл не пишу.");
  process.exit(1);
}
console.log(text);
