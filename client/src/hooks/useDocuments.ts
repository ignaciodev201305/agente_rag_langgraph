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

/** Aviso informativo de un adjunto (por ejemplo, un PDF con páginas sin texto). */
interface Notice {
  source: string
  message: string
}

/**
 * `threadId` es la conversación abierta (null si todavía no tiene id);
 * `ensureThreadId` le asigna uno para poder adjuntar antes del primer mensaje.
 */
export function useDocuments(threadId: string | null, ensureThreadId: () => string) {
  // La lista se guarda con su thread: al cambiar de conversación no se muestra la anterior.
  const [listed, setListed] = useState<{
    threadId: string
    sources: string[]
    versions: Record<string, string | null>
  } | null>(null)
  const [selection, setSelection] = useState<Selection | null>(null)
  // Los avisos también se guardan con su thread: cambiar de conversación los descarta.
  const [notices, setNotices] = useState<{ threadId: string; notices: Notice[] } | null>(null)
  const [busy, setBusy] = useState(false)
  const [errors, setErrors] = useState<string[]>([])
  const threadRef = useRef(threadId)
  useEffect(() => {
    threadRef.current = threadId
  })

  const refresh = useCallback(async (id: string) => {
    try {
      const { sources, versions } = await listDocuments(id)
      setListed({ threadId: id, sources, versions: versions ?? {} })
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
        // Los avisos son informativos: el archivo sí se indexó con sus páginas legibles.
        setNotices({
          threadId: id,
          notices: result.files.flatMap((f) =>
            f.warning ? [{ source: f.name, message: `${f.name}: ${f.warning}` }] : [],
          ),
        })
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
        // El aviso era de ese archivo: al quitarlo deja de tener sentido.
        setNotices((current) =>
          current && current.threadId === id
            ? { ...current, notices: current.notices.filter((n) => n.source !== source) }
            : current,
        )
        await refresh(id)
      } catch (e) {
        setErrors([message(e, 'No se pudo quitar el adjunto.')])
      } finally {
        setBusy(false)
      }
    },
    [refresh],
  )

  const dismissWarnings = useCallback(() => setNotices(null), [])

  const sources = useMemo(
    () => (threadId && listed?.threadId === threadId ? listed.sources : []),
    [threadId, listed],
  )

  // Versión activa de cada archivo: el panel de una cita avisa si el archivo cambió.
  const versions = useMemo(
    () => (threadId && listed?.threadId === threadId ? listed.versions : {}),
    [threadId, listed],
  )

  // Si ya se sabe qué archivos tiene el hilo (para no avisar de versiones mientras carga).
  const known = Boolean(threadId && listed?.threadId === threadId)

  // Avisos de la conversación abierta; los de otra quedan fuera hasta volver a ella.
  const warnings = useMemo(
    () => (threadId && notices?.threadId === threadId ? notices.notices.map((n) => n.message) : []),
    [threadId, notices],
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
    versions,
    known,
    selectedSources,
    scope,
    selectable: sources.length >= 2,
    toggle,
    selectAll,
    busy,
    errors,
    warnings,
    dismissWarnings,
    attach,
    remove,
  }
}

export type DocumentsState = ReturnType<typeof useDocuments>
