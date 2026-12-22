/**
 * Playwright end-to-end config. Starts the real backend (serving the built SPA from dist/)
 * on port 8766 with a throwaway data folder, so tests never touch real data.
 * Run: npm run build && npm run e2e
 */
import os from 'node:os'
import path from 'node:path'
import { defineConfig, devices } from '@playwright/test'

const PORT = 8766
const dataDir = path.join(os.tmpdir(), `saarini-e2e-${process.pid}`)

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    viewport: { width: 1366, height: 768 },
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 768 } },
    },
  ],
  webServer: {
    command: `uv run --project ../backend saarini serve --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: { SAARINI_DATA_DIR: dataDir, SAARINI_E2E: '1' },
  },
})
