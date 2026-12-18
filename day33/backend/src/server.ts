import { pathToFileURL } from "node:url";
import { runTurn } from "./agent.js";
import { loadConfig, type AppConfig } from "./config.js";
import { FaultControl } from "./fault.js";
import { createServer } from "./http.js";
import { Monitor, resolveMonitorDirectory } from "./metrics.js";
import { PendingBook } from "./pending.js";
import { BriefStore } from "./store.js";

export function createApp(options: {
  config: AppConfig;
  store?: BriefStore;
  pending?: PendingBook;
  fetchImpl?: typeof fetch;
  monitorFetch?: typeof fetch;
  monitor?: Monitor;
  fault?: FaultControl;
}): { server: ReturnType<typeof createServer>; store: BriefStore; pending: PendingBook; monitor: Monitor; fault: FaultControl } {
  const store = options.store ?? new BriefStore();
  const pending = options.pending ?? new PendingBook();
  const fault = options.fault ?? new FaultControl(options.config.faultLatencyMs);
  const monitor = options.monitor ?? new Monitor({
    directory: resolveMonitorDirectory(options.config.monitoringDir),
    budgetDailyUsd: options.config.budgetDailyUsd,
    budgetHourlyUsd: options.config.budgetHourlyUsd,
    alertErrorRate: options.config.alertErrorRate,
    alertMinRequests: options.config.alertMinRequests,
    fault,
  });
  const server = createServer({
    config: options.config,
    store,
    pending,
    monitor,
    fault,
    modelFetch: options.fetchImpl,
    monitorFetch: options.monitorFetch,
    ask: (request) => runTurn({
      request,
      config: options.config,
      store,
      pending,
      fetchImpl: options.fetchImpl,
      monitor,
      fault,
    }),
  });
  return { server, store, pending, monitor, fault };
}

export function start(): void {
  const config = loadConfig();
  const { server } = createApp({ config });
  server.listen(config.port, "0.0.0.0", () => {
    console.log(`day33 backend http://0.0.0.0:${config.port} model=${config.model} key=${config.apiKey ? "yes" : "no"}`);
  });
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  start();
}
