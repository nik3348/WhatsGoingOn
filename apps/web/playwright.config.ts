import { defineConfig } from '@playwright/test'

const reuseExistingServer = !process.env.CI

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/global-setup.ts',
  fullyParallel: false,
  reporter: 'list',
  use: {
    baseURL: 'http://localhost:3000',
  },
  webServer: [
    {
      command: 'uv run uvicorn app.main:app --port 8000',
      cwd: '../api',
      url: 'http://localhost:8000/health',
      reuseExistingServer,
      timeout: 120_000,
      env: { FAKE_PROVIDERS: '1' },
    },
    {
      command: 'pnpm dev',
      cwd: '.',
      url: 'http://localhost:3000',
      reuseExistingServer,
      timeout: 120_000,
    },
  ],
})
