import { defineConfig } from "@playwright/test";
import { tmpdir } from "node:os";
import { join } from "node:path";

const baseURL = "http://127.0.0.1:3197";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 45_000,
  expect: { timeout: 15_000 },
  use: {
    baseURL,
    viewport: { width: 1440, height: 960 },
    reducedMotion: "reduce",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
    launchOptions: {
      executablePath: process.env.CHROMIUM_PATH,
      args: ["--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
    },
  },
  webServer: {
    cwd: "..",
    command: "python -m uvicorn src.api.main:app --host 127.0.0.1 --port 3197 --log-level warning",
    url: baseURL + "/dashboard/",
    env: { DATABASE_URL: "sqlite:///" + join(tmpdir(), `ca-playwright-${process.pid}.db`) },
  },
});
