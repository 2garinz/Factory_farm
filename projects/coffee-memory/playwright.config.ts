import fs from "node:fs";
import { defineConfig } from "@playwright/test";

const LOCAL_CHROMIUM_CANDIDATES = [
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
];

function resolveChromiumExecutablePath(): string | undefined {
  const fromEnv = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH?.trim();
  if (fromEnv && fs.existsSync(fromEnv)) {
    return fromEnv;
  }
  if (!process.env.CI) {
    for (const candidate of LOCAL_CHROMIUM_CANDIDATES) {
      if (fs.existsSync(candidate)) {
        return candidate;
      }
    }
  }
  return undefined;
}

const executablePath = resolveChromiumExecutablePath();

export default defineConfig({
  testDir: "./tests/playwright",
  timeout: 30000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"], ["junit", { outputFile: "reports/playwright-junit.xml" }]],
  use: {
    headless: true,
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
  },
});
