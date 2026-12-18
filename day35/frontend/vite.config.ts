import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const root = path.dirname(fileURLToPath(import.meta.url));

export default defineConfig({
  resolve: {
    alias: {
      "@day35/shared": path.resolve(root, "../shared/src/index.ts"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5177,
    proxy: {
      "/api": "http://127.0.0.1:8785",
      "/metrics": "http://127.0.0.1:8785",
    },
  },
  preview: {
    host: "127.0.0.1",
    port: 4177,
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
