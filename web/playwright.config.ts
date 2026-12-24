import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './tests',
  timeout: 30_000,
  retries: 0,
  use: {
    baseURL: 'http://127.0.0.1:4173/iddaadayiz/',
    headless: true,
  },
  webServer: {
    command: 'npm run preview',
    url: 'http://127.0.0.1:4173/iddaadayiz/',
    reuseExistingServer: !process.env.CI,
    timeout: 30_000,
  },
});
