import { pathToFileURL } from "node:url";
import { loadConfig } from "./config.js";
import { createServer } from "./http.js";
import { makeBrief } from "./service.js";

export function start(): void {
  const config = loadConfig();
  const server = createServer({
    config,
    makeBrief: (request) => makeBrief(request, config),
  });
  server.listen(config.port, "0.0.0.0", () => {
    console.log(`day31 backend http://0.0.0.0:${config.port} model=${config.model} key=${config.apiKey ? "yes" : "no"}`);
  });
}

const entry = process.argv[1] ? pathToFileURL(process.argv[1]).href : "";
if (entry === import.meta.url) {
  start();
}
