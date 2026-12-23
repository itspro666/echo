/**
 * The lint gate is only worth having if it actually fails. These tests run the
 * real configuration over snippets, so a missing or neutered config shows up as
 * a failing test rather than as a green CI job that checks nothing.
 */
import { describe, expect, it } from "vitest";
import { ESLint } from "eslint";

const eslint = new ESLint({ cwd: process.cwd() });

async function lint(code: string, filePath = "src/snippet.ts") {
  const [result] = await eslint.lintText(code, { filePath });
  return result;
}

function ruleIds(result: Awaited<ReturnType<typeof lint>>): string[] {
  return result.messages.map((message) => message.ruleId ?? "").filter(Boolean);
}

describe("eslint configuration", () => {
  it("applies to TypeScript and TSX sources", async () => {
    const ts = await eslint.calculateConfigForFile("src/lib/api.ts");
    const tsx = await eslint.calculateConfigForFile("src/pages/Chat.tsx");

    expect(ts.rules?.["@typescript-eslint/no-unused-vars"]).toBeTruthy();
    expect(tsx.rules?.["react-hooks/rules-of-hooks"]).toBeTruthy();
  });

  it("flags an unused variable", async () => {
    const result = await lint("const unused = 1;\nexport const used = 2;\n");

    expect(ruleIds(result)).toContain("@typescript-eslint/no-unused-vars");
    expect(result.errorCount).toBeGreaterThan(0);
  });

  it("flags a hook called conditionally", async () => {
    const result = await lint(
      `import { useState } from "react";

export function Widget({ flag }: { flag: boolean }) {
  if (flag) {
    const [value] = useState(0);
    return <p>{value}</p>;
  }
  return <p>none</p>;
}
`,
      "src/snippet.tsx",
    );

    expect(ruleIds(result)).toContain("react-hooks/rules-of-hooks");
  });

  it("flags a state update inside an effect body", async () => {
    const result = await lint(
      `import { useEffect, useState } from "react";

export function Widget() {
  const [value, setValue] = useState(0);
  useEffect(() => {
    setValue(1);
  }, []);
  return <p>{value}</p>;
}
`,
      "src/snippet.tsx",
    );

    expect(ruleIds(result)).toContain("react-hooks/set-state-in-effect");
  });

  it("leaves clean code alone", async () => {
    const result = await lint("export const add = (a: number, b: number): number => a + b;\n");

    expect(result.errorCount).toBe(0);
    expect(result.warningCount).toBe(0);
  });
});
