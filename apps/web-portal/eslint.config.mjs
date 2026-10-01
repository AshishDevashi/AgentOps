import javascript from "@eslint/js";
import { defineConfig } from "eslint/config";
import typescript from "typescript-eslint";

export default defineConfig(
  {
    ignores: [
      "dist/**",
      "src/schema.d.ts",
      "playwright-report/**",
      "test-results/**",
    ],
  },
  javascript.configs.recommended,
  typescript.configs.recommended,
);
