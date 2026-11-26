import path from 'node:path'
import { defineConfig, devices } from '@playwright/test'

// Puertos propios del e2e (el 8765 y el 5173 pueden estar ocupados por otros procesos).
const API_PORT = Number(process.env.E2E_API_PORT ?? 8754)
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 5174)
const API_KEY = 'e2e-test-key' // la misma que fija tests/e2e_app.py
const root = path.resolve(import.meta.dirname, '..')
const python = path.join(root, '.venv', 'Scripts', 'python')

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  reporter: 'list',
  use: { baseURL: `http://localhost:${WEB_PORT}`, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      // Backend real con modelos fake, embeddings fake y Tavily mock (sin red).
      command: `"${python}" -m uvicorn tests.e2e_app:app --host 127.0.0.1 --port ${API_PORT}`,
      cwd: root,
      url: `http://127.0.0.1:${API_PORT}/health`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: 'npm run dev',
      cwd: import.meta.dirname,
      url: `http://localhost:${WEB_PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
      env: {
        WEB_PORT: String(WEB_PORT),
        API_TARGET: `http://127.0.0.1:${API_PORT}`,
        API_KEY,
      },
    },
  ],
})
