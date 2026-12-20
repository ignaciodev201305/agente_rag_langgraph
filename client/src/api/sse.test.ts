import { describe, expect, it, vi } from 'vitest'
import { readSseEvents, streamChat } from './sse'
import type { SseEvent } from './types'

const encoder = new TextEncoder()

function responseFrom(chunks: string[]): Response {
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c))
      controller.close()
    },
  })
  return new Response(stream)
}

async function collect(chunks: string[]): Promise<SseEvent[]> {
  const out: SseEvent[] = []
  for await (const e of readSseEvents(responseFrom(chunks))) out.push(e)
  return out
}

const DONE =
  'event: done\ndata: {"thread_id":"t1","usage":{"tokens":1,"searches":0,"tool_calls":0,"cost_usd":0.1},"truncated":false}\n\n'

describe('readSseEvents', () => {
  it('une un evento partido entre chunks (incluso dentro de un carácter)', async () => {
    const full = 'event: token\ndata: {"text":"ñandú"}\n\n'
    const bytes = encoder.encode(full)
    const cut = full.indexOf('ñ') + 1 // parte los bytes de la ñ
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(bytes.slice(0, cut))
        c.enqueue(bytes.slice(cut))
        c.close()
      },
    })
    const out: SseEvent[] = []
    for await (const e of readSseEvents(new Response(stream))) out.push(e)
    expect(out).toEqual([{ type: 'token', text: 'ñandú' }])
  })

  it('lee varios eventos en un solo chunk', async () => {
    const events = await collect([
      'event: token\ndata: {"text":"a"}\n\nevent: token\ndata: {"text":"b"}\n\n' + DONE,
    ])
    expect(events.map((e) => e.type)).toEqual(['token', 'token', 'done'])
  })

  it('descarta eventos inválidos sin cortar el stream', async () => {
    const events = await collect([
      'event: token\ndata: {no es json}\n\n',
      'event: token\ndata: {"text":5}\n\n',
      'event: desconocido\ndata: {}\n\n',
      'event: token\ndata: {"text":"ok"}\n\n',
      DONE,
    ])
    expect(events.map((e) => e.type)).toEqual(['token', 'done'])
  })

  it('corta el stream en el evento error', async () => {
    const events = await collect([
      'event: token\ndata: {"text":"a"}\n\n',
      'event: error\ndata: {"message":"falló"}\n\n',
      'event: token\ndata: {"text":"no debería llegar"}\n\n',
    ])
    expect(events).toEqual([
      { type: 'token', text: 'a' },
      { type: 'error', message: 'falló' },
    ])
  })

  it('termina tras done aunque lleguen más datos', async () => {
    const events = await collect([DONE + 'event: token\ndata: {"text":"x"}\n\n'])
    expect(events).toHaveLength(1)
    expect(events[0]).toMatchObject({ type: 'done', threadId: 't1', documentId: null })
  })
})

describe('streamChat', () => {
  it('manda en el cuerpo los sources del alcance elegido', async () => {
    const fetchMock = vi.fn().mockResolvedValue(responseFrom([DONE]))
    vi.stubGlobal('fetch', fetchMock)
    try {
      await streamChat(
        { query: 'q', mode: 'fast', sources: ['propuesta_a.pdf'] },
        new AbortController().signal,
      )
      const init = fetchMock.mock.calls[0][1] as RequestInit
      expect(JSON.parse(String(init.body))).toEqual({
        query: 'q',
        mode: 'fast',
        sources: ['propuesta_a.pdf'],
        stream: true,
      })
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
