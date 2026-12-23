import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    // Pure-logic suites run in the node environment; component tests can opt
    // into jsdom per file when they arrive.
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
    // Temporary: `main` has no test files yet, so `vitest run` would exit 1 and
    // make the CI gate meaningless. Remove this once the first suite lands.
    passWithNoTests: true,
  },
});
