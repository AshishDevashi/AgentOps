import { defineConfig } from "@playwright/test";

const baseURL = process.env.AGENTOPS_E2E_ORIGIN;
const captureDirectory = process.env.AGENTOPS_E2E_CAPTURE_DIR;
if (!baseURL || !/^https:\/\/127\.0\.0\.1:\d+$/.test(baseURL)) {
  throw new Error("Playwright requires a disposable loopback AgentOps origin.");
}

export default defineConfig({
  testDir: process.env.AGENTOPS_E2E_DEMO === "1" ? "./demo" : "./e2e",
  workers: 1,
  timeout: 30_000,
  outputDir: captureDirectory ? `${captureDirectory}/operator` : undefined,
  use: {
    baseURL,
    ignoreHTTPSErrors: true,
    video: captureDirectory ? "on" : "off",
  },
});
