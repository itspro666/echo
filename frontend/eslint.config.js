import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";
import globals from "globals";
import tseslint from "typescript-eslint";

/**
 * ESLint flat config for the ECHO frontend.
 *
 * Scope is the application source (`eslint src`), which is what the `lint`
 * script declares. Rules are the JS recommended set, typescript-eslint's
 * recommended set (which also turns off the base rules TypeScript supersedes),
 * the React hooks rules, and Vite's Fast Refresh convention.
 *
 * Nothing is switched off to make the gate pass: if a rule fires, the code is
 * fixed. The one rule that is a warning rather than an error is Fast Refresh,
 * because it only concerns the dev server, and `--max-warnings 0` still fails
 * the build on it.
 */
export default tseslint.config(
  { ignores: ["dist", "node_modules", "coverage"] },
  {
    files: ["src/**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: globals.browser,
    },
    plugins: {
      "react-hooks": reactHooks,
      "react-refresh": reactRefresh,
    },
    rules: {
      ...reactHooks.configs.recommended.rules,
      // Pages export components plus a few helpers; only real component files
      // are affected, and constant exports are fine for Fast Refresh.
      "react-refresh/only-export-components": ["warn", { allowConstantExport: true }],
    },
  },
);
