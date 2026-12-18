import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { day34RootFrom, loadConfig } from "./config.js";
import { executeScenarios, reportWithoutKey } from "./scenarios.js";
import { scrubText } from "./tools.js";

export async function buildLiveReport(): Promise<ReturnType<typeof reportWithoutKey>> {
  const config = loadConfig();
  if (!config.apiKey) {
    return reportWithoutKey(
      "В окружении нет DEEPSEEK_API_KEY. Файлы day34/.env и day02/.env с ключом тоже не найдены. Живой прогон модели не выполнялся, ответы не выдуманы.",
      config.model,
    );
  }
  return executeScenarios({ config, live: true });
}

export function writeRuns(report: unknown, secret: string, metaUrl = import.meta.url): string {
  const file = path.join(day34RootFrom(metaUrl), "runs.json");
  const safe = JSON.parse(scrubText(JSON.stringify(report), secret)) as unknown;
  fs.writeFileSync(file, `${JSON.stringify(safe, null, 2)}\n`);
  return file;
}

async function main(): Promise<void> {
  const config = loadConfig();
  const report = await buildLiveReport();
  const file = writeRuns(report, config.apiKey);
  console.log(JSON.stringify({
    live: report.live,
    provider: report.provider,
    file,
    scenarios: report.scenarios.map((item) => ({ id: item.id, ran: item.ran, passed: item.passed })),
  }));
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  main().catch((error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    console.error(message);
    process.exitCode = 1;
  });
}
