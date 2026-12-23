import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    // Pure-logic suites run in the node environment; component tests can opt
    // into jsdom per file when they arrive.
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}", "tests/**/*.test.{ts,tsx}"],
  },
});
