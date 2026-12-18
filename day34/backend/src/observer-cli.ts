import { pathToFileURL } from "node:url";
import { loadConfig } from "./config.js";
import { FaultControl } from "./fault.js";
import { Monitor, resolveMonitorDirectory, windowMs } from "./metrics.js";
import { buildObserverReport, runObserver } from "./observer.js";

function readArgs(argv: string[]): { window: string; ask: string | null; alerts: boolean; help: boolean } {
  let window = "1h";
  let ask: string | null = null;
  let alerts = false;
  let help = false;
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === "--help" || arg === "-h") help = true;
    else if (arg === "--alerts") alerts = true;
    else if (arg === "--window") window = argv[index + 1] || window, index += 1;
    else if (arg === "--ask") ask = argv[index + 1] || "", index += 1;
    else if (arg.startsWith("--window=")) window = arg.slice("--window=".length);
    else if (arg.startsWith("--ask=")) ask = arg.slice("--ask=".length);
  }
  return { window, ask, alerts, help };
}

export async function runObserverCli(argv: string[]): Promise<number> {
  const args = readArgs(argv);
  if (args.help) {
    console.log("npm run observer -- --window 15m|1h|24h [--ask \"вопрос\"] [--alerts]");
    return 0;
  }
  if (!windowMs(args.window)) {
    console.error("Окно должно быть вида 15m, 1h или 24h");
    return 1;
  }
  const config = loadConfig();
  const fault = new FaultControl(config.faultLatencyMs);
  const monitor = new Monitor({
    directory: resolveMonitorDirectory(config.monitoringDir),
    budgetDailyUsd: config.budgetDailyUsd,
    budgetHourlyUsd: config.budgetHourlyUsd,
    alertErrorRate: config.alertErrorRate,
    alertMinRequests: config.alertMinRequests,
    fault,
  });
  if (args.ask !== null) {
    const result = await runObserver({ question: args.ask, window: args.window, config, monitor });
    console.log(result.answer);
    if (result.note) console.log(`\n${result.note}`);
    return 0;
  }
  const report = await buildObserverReport({ window: args.window, config, monitor });
  if (!report.ok) {
    console.error(report.error);
    return 1;
  }
  if (args.alerts) {
    console.log(JSON.stringify(report.report.alerts, null, 2));
    return 0;
  }
  console.log(report.markdown);
  return 0;
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  runObserverCli(process.argv.slice(2)).then((code) => {
    process.exitCode = code;
  }).catch((error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    console.error(message);
    process.exitCode = 1;
  });
}
