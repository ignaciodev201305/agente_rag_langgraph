// @vitest-environment node
import { createServer as createHttpServer, type Server } from 'node:http'
import { afterAll, beforeAll, expect, test } from 'vitest'
import { createServer as createViteServer, type ViteDevServer } from 'vite'

let upstream: Server
let vite: ViteDevServer
let port: number
let forwarded = 0
let apiKey: string | string[] | undefined
const oldPort = process.env.WEB_PORT
const oldTarget = process.env.API_TARGET
const oldKey = process.env.API_KEY

async function listen(server: Server): Promise<number> {
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
  const address = server.address()
  if (!address || typeof address === 'string') throw new Error('Missing TCP address')
  return address.port
}

beforeAll(async () => {
  upstream = createHttpServer((req, res) => {
    forwarded++
    apiKey = req.headers['x-api-key']
    res.end('ok')
  })
  const upstreamPort = await listen(upstream)
  const reservation = createHttpServer()
  port = await listen(reservation)
  await new Promise<void>((resolve, reject) => reservation.close((err) => err ? reject(err) : resolve()))
  process.env.WEB_PORT = String(port)
  process.env.API_TARGET = `http://127.0.0.1:${upstreamPort}`
  process.env.API_KEY = 'test-key'
  vite = await createViteServer({ configFile: './vite.config.ts', logLevel: 'silent' })
  await vite.listen()
})

afterAll(async () => {
  await vite?.close()
  if (upstream) await new Promise<void>((resolve, reject) => upstream.close((err) => err ? reject(err) : resolve()))
  if (oldPort === undefined) delete process.env.WEB_PORT
  else process.env.WEB_PORT = oldPort
  if (oldTarget === undefined) delete process.env.API_TARGET
  else process.env.API_TARGET = oldTarget
  if (oldKey === undefined) delete process.env.API_KEY
  else process.env.API_KEY = oldKey
})

test('el proxy solo acepta el mismo origen y no habilita CORS', async () => {
  const base = `http://127.0.0.1:${port}`
  const before = forwarded
  for (const [path, origin, method] of [
    ['/api/documents', `http://localhost:${port + 1}`, 'GET'],
    ['/api/documents', `http://127.0.0.1:${port + 1}`, 'POST'],
    ['/api/documents', `http://localhost:${port}`, 'GET'],
    ['/api-other', 'null', 'GET'],
  ]) {
    const response = await fetch(`${base}${path}`, { method, headers: { Origin: origin } })
    expect(response.status).toBe(403)
    expect(response.headers.get('access-control-allow-origin')).toBeNull()
  }
  expect(forwarded).toBe(before)
  const sameOrigin = await fetch(`${base}/api/documents`, { headers: { Origin: base } })
  expect(sameOrigin.status).toBe(200)
  expect(sameOrigin.headers.get('access-control-allow-origin')).toBeNull()
  expect(apiKey).toBe('test-key')
  expect((await fetch(`${base}/api/documents`)).status).toBe(200)
  expect(forwarded).toBe(before + 2)
})
