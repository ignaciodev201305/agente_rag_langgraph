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
  const port = Number(process.env.WEB_PORT ?? env.WEB_PORT ?? 5173)
  return {
    plugins: [
      {
        name: 'protect-api-proxy',
        configureServer(server) {
          server.middlewares.use((req, res, next) => {
            const origin = req.headers.origin
            const host = req.headers.host
            const allowedHosts = [`127.0.0.1:${port}`, `localhost:${port}`]
            if (req.url?.startsWith('/api') && origin !== undefined &&
                (!host || !allowedHosts.includes(host) || origin !== `http://${host}`)) {
              res.statusCode = 403
              res.end('Forbidden')
              return
            }
            next()
          })
        },
      },
      react(),
      tailwindcss(),
    ],
    resolve: { alias: { '@': path.resolve(import.meta.dirname, 'src') } },
    server: {
      host: '127.0.0.1',
      port,
      strictPort: true,
      cors: false,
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
