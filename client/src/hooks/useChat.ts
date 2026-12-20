// Hook del chat: dispara el stream SSE y lo vuelca al reducer; permite abortar y abrir un thread.
import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { getThread, getThreadContext } from '@/api/client'
import { streamChat } from '@/api/sse'
import type { Mode } from '@/api/types'
import { chatReducer, initialChatState } from './chatReducer'

const CUT_OFF = 'La conexión se cortó antes de terminar la respuesta.'

export function useChat(onFinished?: () => void) {
  const [state, dispatch] = useReducer(chatReducer, initialChatState)
  const [loadingThread, setLoadingThread] = useState(false)
  // La corrida vigente: si deja de ser esta, los resultados de una corrida vieja se descartan.
  const abortRef = useRef<AbortController | null>(null)
  // Contador del último pedido de abrir un thread.
  const openRef = useRef(0)
  const threadRef = useRef<string | null>(null)
  const onFinishedRef = useRef(onFinished)
  useEffect(() => {
    onFinishedRef.current = onFinished
    threadRef.current = state.threadId
  })

  const abort = useCallback(() => abortRef.current?.abort(), [])
  useEffect(() => () => abortRef.current?.abort(), [])

  /** Invalida la corrida y la apertura de thread en curso, sin que despachen nada más. */
  const cancelInFlight = useCallback(() => {
    openRef.current += 1
    abortRef.current?.abort()
    abortRef.current = null
  }, [])

  const send = useCallback(
    async (query: string, mode: Mode, sources?: string[]) => {
      cancelInFlight()
      setLoadingThread(false)
      const controller = new AbortController()
      abortRef.current = controller
      const current = () => abortRef.current === controller
      dispatch({ type: 'submit', query, sources })
      let finished = false
      try {
        const events = await streamChat(
          { query, mode, thread_id: threadRef.current ?? undefined, sources },
          controller.signal,
        )
        for await (const event of events) {
          if (!current()) return
          dispatch({ type: 'event', event })
          if (event.type === 'done' || event.type === 'error') finished = true
        }
        if (!current()) return
        if (controller.signal.aborted) dispatch({ type: 'abort' })
        else if (!finished) dispatch({ type: 'fail', message: CUT_OFF })
      } catch (e) {
        if (!current()) return
        if (controller.signal.aborted) dispatch({ type: 'abort' })
        else dispatch({ type: 'fail', message: e instanceof Error ? e.message : CUT_OFF })
      } finally {
        if (current()) {
          abortRef.current = null
          onFinishedRef.current?.()
        }
      }
    },
    [cancelInFlight],
  )

  const openThread = useCallback(
    async (threadId: string) => {
      cancelInFlight()
      const ticket = openRef.current
      setLoadingThread(true)
      try {
        // El indicador de contexto es accesorio: si falla, se abre igual la conversación.
        const [messages, context] = await Promise.all([
          getThread(threadId),
          getThreadContext(threadId).catch(() => null),
        ])
        if (ticket === openRef.current) dispatch({ type: 'load', threadId, messages, context })
      } catch (e) {
        if (ticket === openRef.current) {
          dispatch({ type: 'fail', message: e instanceof Error ? e.message : 'No se pudo abrir.' })
        }
      } finally {
        if (ticket === openRef.current) setLoadingThread(false)
      }
    },
    [cancelInFlight],
  )

  const reset = useCallback(() => {
    cancelInFlight()
    setLoadingThread(false)
    threadRef.current = null
    dispatch({ type: 'reset' })
  }, [cancelInFlight])

  /** Devuelve el id de la conversación abierta; si es nueva, le genera uno (UUID). */
  const ensureThreadId = useCallback(() => {
    if (threadRef.current) return threadRef.current
    const id = crypto.randomUUID()
    threadRef.current = id
    dispatch({ type: 'assign', threadId: id })
    return id
  }, [])

  return { state, loadingThread, send, abort, openThread, reset, ensureThreadId }
}
