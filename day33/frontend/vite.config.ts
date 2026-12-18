import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@day33/shared": path.resolve(root, "../shared/src/index.ts"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5175,
    proxy: {
      "/api": "http://127.0.0.1:8783",
      "/metrics": "http://127.0.0.1:8783",
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 4175,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
