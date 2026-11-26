// Hook del historial: lista paginada de conversaciones.
import { useCallback, useEffect, useRef, useState } from 'react'
import { listThreads } from '@/api/client'
import type { ThreadSummary } from '@/api/types'

export function useThreads() {
  const [items, setItems] = useState<ThreadSummary[]>([])
  const [nextOffset, setNextOffset] = useState<number | null>(null)
  const refreshing = useRef(false)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(async () => {
    refreshing.current = true
    try {
      const page = await listThreads(0)
      setItems(page.items)
      setNextOffset(page.next_offset)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cargar el historial.')
    } finally {
      refreshing.current = false
    }
  }, [])

  const loadMore = useCallback(async () => {
    if (nextOffset === null || refreshing.current) return
    try {
      const page = await listThreads(nextOffset)
      setItems((prev) => [...prev, ...page.items])
      setNextOffset(page.next_offset)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo cargar el historial.')
    }
  }, [nextOffset])

  useEffect(() => {
    // Carga inicial: el setState ocurre cuando resuelve el fetch, no en el render.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh()
  }, [refresh])

  return { items, error, hasMore: nextOffset !== null, refresh, loadMore }
}
