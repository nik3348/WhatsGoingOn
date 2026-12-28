import { defineConfig } from '@playwright/test'

const reuseExistingServer = !process.env.CI
// Set WEB_PORT when something else already uses port 3000.
const webPort = process.env.WEB_PORT ?? '3000'
const webOrigin = `http://localhost:${webPort}`

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  fullyParallel: false,
  reporter: 'list',
  use: {
    baseURL: webOrigin,
  },
  webServer: [
    {
      command: 'uv run uvicorn app.main:app --port 8000',
      cwd: '../api',
      url: 'http://localhost:8000/health',
      reuseExistingServer,
      timeout: 120_000,
      env: {
        FAKE_PROVIDERS: '1',
        GUEST_DAILY_ASKS: '0',
        WEB_ORIGIN: webOrigin,
      },
    },
    {
      command: `node_modules/.bin/vite dev --port ${webPort} --strictPort`,
      cwd: '.',
      url: webOrigin,
      reuseExistingServer,
      timeout: 120_000,
    },
  ],
})
