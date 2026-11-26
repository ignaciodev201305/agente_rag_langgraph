// Hook de adjuntos de la conversación: listar, subir (validado) y borrar sus PDF/DOCX.
import { useCallback, useEffect, useRef, useState } from 'react'
import { deleteDocument, listDocuments, uploadDocuments } from '@/api/client'
import { validateFiles } from '@/lib/files'

const message = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

/**
 * `threadId` es la conversación abierta (null si todavía no tiene id);
 * `ensureThreadId` le asigna uno para poder adjuntar antes del primer mensaje.
 */
export function useDocuments(threadId: string | null, ensureThreadId: () => string) {
  // La lista se guarda con su thread: al cambiar de conversación no se muestra la anterior.
  const [listed, setListed] = useState<{ threadId: string; sources: string[] } | null>(null)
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

  const sources = threadId && listed?.threadId === threadId ? listed.sources : []
  return { sources, busy, errors, attach, remove }
}

export type DocumentsState = ReturnType<typeof useDocuments>
