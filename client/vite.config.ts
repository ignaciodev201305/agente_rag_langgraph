import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { loadEnv } from 'vite'
import { defineConfig } from 'vitest/config'

// La API key se lee del .env de la raíz (sin prefijo VITE_) y la inyecta el proxy:
// nunca llega al bundle del navegador.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '../', '')
  const target = process.env.API_TARGET ?? env.API_TARGET ?? 'http://127.0.0.1:8000'
  return {
    plugins: [react(), tailwindcss()],
    resolve: { alias: { '@': path.resolve(import.meta.dirname, 'src') } },
    server: {
      host: '127.0.0.1',
      port: Number(process.env.WEB_PORT ?? env.WEB_PORT ?? 5173),
      strictPort: true,
      proxy: {
        '/api': {
          target,
          changeOrigin: true,
          headers: { 'X-API-Key': process.env.API_KEY ?? env.API_KEY ?? '' },
        },
      },
    },
    test: { environment: 'jsdom', include: ['src/**/*.test.{ts,tsx}'] },
  }
})
