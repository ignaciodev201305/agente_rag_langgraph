// Stream SSE sobre fetch: `eventsource-parser` decodifica el protocolo y acá se valida cada evento.
import { createParser } from 'eventsource-parser'
import { ApiError, errorFromResponse } from './client'
import { parseSseEvent, type ChatRequest, type SseEvent } from './types'

/**
 * Lee un Response SSE y emite eventos tipados.
 * Descarta los eventos que no cumplen el contrato; corta tras `done` o `error`.
 */
export async function* readSseEvents(res: Response): AsyncGenerator<SseEvent> {
  if (!res.body) throw new ApiError(res.status, 'La respuesta no tiene cuerpo.')
  const queue: SseEvent[] = []
  const parser = createParser({
    onEvent(message) {
      let data: unknown
      try {
        data = JSON.parse(message.data)
      } catch {
        return
      }
      const event = parseSseEvent(message.event ?? 'message', data)
      if (event) queue.push(event)
    },
  })
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) return
      parser.feed(value)
      while (queue.length > 0) {
        const event = queue.shift()!
        yield event
        if (event.type === 'done' || event.type === 'error') return
      }
    }
  } finally {
    await reader.cancel().catch(() => undefined)
  }
}

/** Hace el POST de chat con `stream=true` y devuelve el generador de eventos. */
export async function streamChat(
  request: Omit<ChatRequest, 'stream'>,
  signal: AbortSignal,
): Promise<AsyncGenerator<SseEvent>> {
  let res: Response
  try {
    res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      body: JSON.stringify({ ...request, stream: true }),
      signal,
    })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'No se pudo conectar con el servidor.')
  }
  if (!res.ok) throw await errorFromResponse(res)
  return readSseEvents(res)
}
