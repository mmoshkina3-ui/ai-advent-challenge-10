import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@day34/shared": path.resolve(root, "../shared/src/index.ts"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5176,
    proxy: {
      "/api": "http://127.0.0.1:8784",
      "/metrics": "http://127.0.0.1:8784",
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 4176,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
