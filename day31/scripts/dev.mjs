import { spawn } from "node:child_process";

const children = [
  spawn("npm", ["run", "start", "-w", "@day31/backend"], { stdio: "inherit" }),
  spawn("npm", ["run", "dev", "-w", "@day31/frontend"], { stdio: "inherit" }),
];

function stop() {
  for (const child of children) child.kill("SIGTERM");
}

process.on("SIGINT", stop);
process.on("SIGTERM", stop);

for (const child of children) {
  child.on("exit", (code) => {
    stop();
    process.exit(code ?? 0);
  });
}
