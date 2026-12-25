import { execFileSync } from "node:child_process";
import { defineConfig, devices } from "@playwright/test";

// Pick a free port once. Workers reload this file and read the same value from the environment.
process.env.E2E_PORT ??= execFileSync(
  process.execPath,
  ["-e", "const s=require('node:net').createServer().listen(0,()=>{console.log(s.address().port);s.close()})"],
  { encoding: "utf8" },
).trim();

const port = process.env.E2E_PORT;
const start = `npm run start -- --port ${port}`;

export default defineConfig({
  testDir: "e2e",
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://localhost:${port}`,
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    // Set E2E_SKIP_BUILD=1 when `npm run build` has already run, as in CI.
    command: process.env.E2E_SKIP_BUILD ? start : `npm run build && ${start}`,
    url: `http://localhost:${port}/api/health/live`,
    timeout: 180_000,
    reuseExistingServer: false,
  },
});
