import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

export default defineConfig({
  ...base,
  testMatch: "mvp.spec.ts", testIgnore: [],
  use: { ...base.use, trace: "on" },
  webServer: [],
});
