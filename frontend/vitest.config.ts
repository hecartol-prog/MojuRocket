import { defineConfig } from "vitest/config";
import { resolve } from "path";

export default defineConfig({
  resolve: {
    alias: {
      "@": resolve(__dirname, "."),
    },
  },
  test: {
    exclude: ["e2e/**", "e2e-results/**", "node_modules/**"],
  },
});
