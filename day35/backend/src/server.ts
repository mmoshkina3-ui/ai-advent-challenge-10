import path from "node:path";
import { pathToFileURL } from "node:url";
import { loadConfig, type AppConfig } from "./config.js";
import { FaultControl } from "./fault.js";
import { handleAsk } from "./gate.js";
import { createHub } from "./hub.js";
import { createServer } from "./http.js";
import { Monitor, resolveMonitorDirectory } from "./metrics.js";
import { PendingBook } from "./pending.js";
import { ShootPlanService } from "./shoot.js";
import { BriefStore } from "./store.js";

export function createApp(options: {
  config: AppConfig;
  store?: BriefStore;
  pending?: PendingBook;
  fetchImpl?: typeof fetch;
  monitorFetch?: typeof fetch;
  monitor?: Monitor;
  fault?: FaultControl;
}): { server: ReturnType<typeof createServer>; store: BriefStore; pending: PendingBook; monitor: Monitor; fault: FaultControl; hub: ReturnType<typeof createHub>; plans: ShootPlanService } {
  const directory = resolveMonitorDirectory(options.config.monitoringDir);
  const store = options.store ?? BriefStore.open(path.join(directory, "briefs.json"));
  const pending = options.pending ?? new PendingBook();
  const fault = options.fault ?? new FaultControl(options.config.faultLatencyMs);
  const hub = createHub(options.config);
  const metricsTail: { text: () => string } = { text: () => "" };
  const monitor = options.monitor ?? new Monitor({
    directory,
    budgetDailyUsd: options.config.budgetDailyUsd,
    budgetHourlyUsd: options.config.budgetHourlyUsd,
    alertErrorRate: options.config.alertErrorRate,
    alertMinRequests: options.config.alertMinRequests,
    fault,
    extraMetrics: () => [hub.renderMetrics(), metricsTail.text()].filter(Boolean).join("\n"),
  });
  const plans = new ShootPlanService({
    store,
    config: options.config,
    fetchImpl: options.fetchImpl,
    fault,
    hub,
    monitor,
  });
  metricsTail.text = () => plans.renderMetrics();
  const server = createServer({
    config: options.config,
    store,
    pending,
    plans,
    monitor,
    fault,
    hub,
    modelFetch: options.fetchImpl,
    monitorFetch: options.monitorFetch,
    ask: (request) => handleAsk({
      request,
      config: options.config,
      store,
      pending,
      fetchImpl: options.fetchImpl,
      monitor,
      fault,
      hub,
      plans,
    }),
  });
  return { server, store, pending, monitor, fault, hub, plans };
}

export function start(): void {
  const config = loadConfig();
  const { server } = createApp({ config });
  server.listen(config.port, "0.0.0.0", () => {
    console.log(`day35 backend http://0.0.0.0:${config.port} model=${config.model} key=${config.apiKey ? "yes" : "no"}`);
  });
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  start();
}
