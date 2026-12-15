import { pathToFileURL } from "node:url";
import { runTurn } from "./agent.js";
import { loadConfig, type AppConfig } from "./config.js";
import { createServer } from "./http.js";
import { PendingBook } from "./pending.js";
import { BriefStore } from "./store.js";

export function createApp(options: {
  config: AppConfig;
  store?: BriefStore;
  pending?: PendingBook;
  fetchImpl?: typeof fetch;
}): { server: ReturnType<typeof createServer>; store: BriefStore; pending: PendingBook } {
  const store = options.store ?? new BriefStore();
  const pending = options.pending ?? new PendingBook();
  const server = createServer({
    config: options.config,
    store,
    pending,
    ask: (request) => runTurn({
      request,
      config: options.config,
      store,
      pending,
      fetchImpl: options.fetchImpl,
    }),
  });
  return { server, store, pending };
}

export function start(): void {
  const config = loadConfig();
  const { server } = createApp({ config });
  server.listen(config.port, "0.0.0.0", () => {
    console.log(`day32 backend http://0.0.0.0:${config.port} model=${config.model} key=${config.apiKey ? "yes" : "no"}`);
  });
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  start();
}
