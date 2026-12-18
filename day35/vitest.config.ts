import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "node",
    include: [
      "shared/test/**/*.test.ts",
      "backend/test/**/*.test.ts",
      "frontend/src/**/*.test.ts",
      "mobile/test/**/*.test.ts",
      "test/**/*.test.ts",
    ],
  },
});
