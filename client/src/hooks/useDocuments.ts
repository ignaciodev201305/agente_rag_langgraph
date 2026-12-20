// Hook de adjuntos de la conversación: listar, subir (validado) y borrar sus PDF/DOCX, y
// elegir en cuáles buscar en la próxima pregunta.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { deleteDocument, listDocuments, uploadDocuments } from '@/api/client'
import { validateFiles } from '@/lib/files'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

/** Filtro explícito: subconjunto no vacío y estricto de los archivos del hilo (null = todos). */
interface Selection {
  threadId: string
  sources: string[]
  /** Archivos que existían al elegir; los subidos después se suman solos. */
  known: string[]
}

/**
 * `threadId` es la conversación abierta (null si todavía no tiene id);
 * `ensureThreadId` le asigna uno para poder adjuntar antes del primer mensaje.
 */
export function useDocuments(threadId: string | null, ensureThreadId: () => string) {
  // La lista se guarda con su thread: al cambiar de conversación no se muestra la anterior.
  const [listed, setListed] = useState<{ threadId: string; sources: string[] } | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const threadRef = useRef(threadId)
  useEffect(() => {
    threadRef.current = threadId
  })

  const refresh = useCallback(async (id: string) => {
    try {
      const { sources } = await listDocuments(id)
      setListed({ threadId: id, sources })
    } catch (e) {
      if (threadRef.current === id) setErrors([message(e, 'No se pudieron cargar los adjuntos.')])
    }
  }, [])

  useEffect(() => {
    // El setState ocurre al resolver el fetch (sincroniza con el servidor), no en el efecto.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    if (threadId) void refresh(threadId)
  }, [threadId, refresh])

  const attach = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return
      const problems = validateFiles(files)
      setErrors(problems)
      if (problems.length > 0) return
      const id = ensureThreadId()
      setBusy(true)
      try {
        const result = await uploadDocuments(id, files)
        setErrors(result.rejected.map((r) => `${r.name || '(sin nombre)'}: ${r.reason}`))
        await refresh(id)
      } catch (e) {
        setErrors([message(e, 'No se pudo subir el archivo.')])
      } finally {
        setBusy(false)
      }
    },
    [ensureThreadId, refresh],
  )

  const remove = useCallback(
    async (source: string) => {
      const id = threadRef.current
      if (!id) return
      setBusy(true)
      setErrors([])
      try {
        await deleteDocument(id, source)
        await refresh(id)
      } catch (e) {
        setErrors([message(e, 'No se pudo quitar el adjunto.')])
      } finally {
        setBusy(false)
      }
    },
    [refresh],
  )

  const sources = useMemo(
    () => (threadId && listed?.threadId === threadId ? listed.sources : []),
    [threadId, listed],
  )

  // Selección efectiva: se deriva de la lista indexada para no arrastrar archivos borrados
  // ni de otra conversación, y para sumar los recién subidos.
  const selectedSources = useMemo(() => {
    if (!threadId || selection?.threadId !== threadId || sources.length === 0) return sources
    const kept = selection.sources.filter((s) => sources.includes(s))
    const added = sources.filter((s) => !selection.known.includes(s))
    const next = [...kept, ...added]
    return next.length > 0 && next.length < sources.length ? next : sources
  }, [threadId, selection, sources])

  // Solo se manda el filtro cuando es un subconjunto estricto: "todos" viaja como ausencia.
  const scope = selectedSources.length < sources.length ? selectedSources : undefined

  const toggle = useCallback(
    (source: string) => {
      if (!threadId) return
      const active = selectedSources.includes(source)
        ? selectedSources.filter((s) => s !== source)
        : [...selectedSources, source]
      // Sin ninguno activo se vuelve a "todos": no se puede preguntar por ningún archivo.
      if (active.length === 0 || active.length === sources.length) setSelection(null)
      else setSelection({ threadId, sources: active, known: sources })
    },
    [threadId, sources, selectedSources],
  )

  const selectAll = useCallback(() => setSelection(null), [])

  return {
    sources,
    selectedSources,
    scope,
    selectable: sources.length >= 2,
    toggle,
    selectAll,
    busy,
    errors,
    attach,
    remove,
  }
}

export type DocumentsState = ReturnType<typeof useDocuments>
