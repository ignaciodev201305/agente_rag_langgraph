import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { SseEvent, ThreadMessage } from '@/api/types'
import { useChat } from './useChat'

vi.mock('@/api/client', () => ({
  getThread: vi.fn(),
  getThreadContext: vi.fn().mockResolvedValue(null),
}))
vi.mock('@/api/sse', () => ({ streamChat: vi.fn() }))

const { getThread } = await import('@/api/client')
const { streamChat } = await import('@/api/sse')

/** Promesa resuelta a mano. */
function deferred<T>() {
  let resolve!: (v: T) => void
  const promise = new Promise<T>((r) => (resolve = r))
  return { promise, resolve }
}

/** Stream falso: emite lo que se le empuja y termina con `end()`. */
function controlledStream() {
  const queue: SseEvent[] = []
  let wake: (() => void) | null = null
  let ended = false
  async function* gen(): AsyncGenerator<SseEvent> {
    for (;;) {
      if (queue.length > 0) {
        const e = queue.shift()!
        yield e
        if (e.type === 'done' || e.type === 'error') return // como readSseEvents
      }
      else if (ended) return
      else await new Promise<void>((r) => (wake = r))
    }
  }
  return {
    stream: gen(),
    push(e: SseEvent) {
      queue.push(e)
      wake?.()
    },
    end() {
      ended = true
      wake?.()
    },
  }
}

const msgs = (text: string): ThreadMessage[] => [{ role: 'human', content: text }]
const usage = { tokens: 1, searches: 0, tool_calls: 0, cost_usd: 0 }
const DONE = {
  type: 'done',
  threadId: 't',
  answer: null,
  documentId: null,
  usage: { tokens: 0, searches: 0, tool_calls: 0, cost_usd: 0 },
  truncated: false,
  unsourced: false,
  context: null,
  citations: [],
} as const satisfies SseEvent

beforeEach(() => vi.clearAllMocks())

describe('useChat', () => {
  it('abrir A y después B con A respondiendo tarde deja B', async () => {
    const a = deferred<ThreadMessage[]>()
    vi.mocked(getThread).mockImplementation((id) =>
      id === 'A' ? a.promise : Promise.resolve(msgs('mensaje de B')),
    )
    const { result } = renderHook(() => useChat())
    let pendingA!: Promise<void>
    act(() => {
      pendingA = result.current.openThread('A')
    })
    await act(() => result.current.openThread('B'))
    expect(result.current.state.threadId).toBe('B')
    expect(result.current.loadingThread).toBe(false)
    await act(async () => {
      a.resolve(msgs('mensaje de A'))
      await pendingA
    })
    expect(result.current.state.threadId).toBe('B')
    expect(result.current.state.messages[0].content).toBe('mensaje de B')
  })

  it('un stream abortado no despacha eventos sobre la corrida nueva', async () => {
    const first = controlledStream()
    const second = controlledStream()
    vi.mocked(streamChat).mockResolvedValueOnce(first.stream).mockResolvedValueOnce(second.stream)
    const { result } = renderHook(() => useChat())

    let run1!: Promise<void>
    await act(async () => {
      run1 = result.current.send('uno', 'fast')
    })
    let run2!: Promise<void>
    await act(async () => {
      run2 = result.current.send('dos', 'fast')
    })
    // La corrida vieja sigue emitiendo después de haber sido reemplazada.
    await act(async () => {
      first.push({ type: 'token', text: 'VIEJO' })
      first.push({ ...DONE, threadId: 'viejo', usage })
      await run1
    })
    expect(result.current.state.draft).toBe('')
    expect(result.current.state.threadId).toBeNull()
    expect(result.current.state.status).toBe('streaming')

    await act(async () => {
      second.push({ type: 'token', text: 'nuevo' })
      second.push({ ...DONE, threadId: 'nuevo', usage })
      await run2
    })
    expect(result.current.state.threadId).toBe('nuevo')
    expect(result.current.state.messages.at(-1)?.content).toBe('nuevo')
  })
})
