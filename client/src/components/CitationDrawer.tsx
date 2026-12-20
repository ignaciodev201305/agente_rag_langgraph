// Panel de evidencia de una cita: el fragmento que `buscar_documentos` devolvió en el turno,
// con su archivo, página y versión. Se abre desde un chip de la respuesta; se cierra con Esc,
// con el botón o desde el fondo.
import { useEffect, useId, useRef } from 'react'
import type { Citation } from '@/api/types'
import { CloseIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n/I18nProvider'
import { isStaleCitation, versionLabel } from '@/lib/citations'

interface Props {
  citations: Citation[]
  index: number
  onNavigate: (index: number) => void
  onClose: () => void
  /** Archivos que hoy tiene el hilo, para detectar una cita de un archivo quitado. */
  sources: string[]
  /** Versión activa de cada archivo del hilo, para detectar una cita de otra versión. */
  versions: Record<string, string | null>
  /** false mientras no se sabe qué archivos tiene el hilo: mejor no avisar de más. */
  known: boolean
}

export function CitationDrawer({
  citations,
  index,
  onNavigate,
  onClose,
  sources,
  versions,
  known,
}: Props) {
  const { t } = useI18n()
  const titleId = useId()
  const panelRef = useRef<HTMLElement>(null)
  const citation = citations[index]
  const stale = citation ? isStaleCitation(citation, sources, versions, known) : false

  useEffect(() => {
    panelRef.current?.focus()
  }, [])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [onClose])

  if (!citation) return null

  return (
    <>
      <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-40 bg-black/40" />
      <aside
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        className="fixed inset-y-0 right-0 z-50 flex w-full max-w-md flex-col border-l border-border bg-surface text-foreground shadow-xl outline-none"
      >
        <header className="flex items-start gap-3 border-b border-border p-4">
          <div className="min-w-0 flex-1">
            <p className="text-xs tracking-wide text-muted-foreground uppercase">
              {t.citation.eyebrow}
            </p>
            <h2 id={titleId} className="mt-1 text-base font-medium break-all">
              {citation.source}
            </h2>
            <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              {citation.page !== null && <span>{t.citation.page(citation.page)}</span>}
              {citation.doc_version && (
                <span title={citation.doc_version}>{versionLabel(citation.doc_version)}</span>
              )}
            </p>
          </div>
          <Button variant="ghost" size="icon-sm" aria-label={t.citation.closeAria} onClick={onClose}>
            <CloseIcon />
          </Button>
        </header>

        {stale && (
          <p className="border-b border-border bg-muted px-4 py-2 text-xs text-muted-foreground">
            {t.citation.staleNotice}
          </p>
        )}

        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {/* Texto plano del fragmento recuperado: nunca se interpreta como HTML. */}
          <p className="text-sm whitespace-pre-wrap [overflow-wrap:anywhere]">{citation.excerpt}</p>
        </div>

        {citations.length > 1 && (
          <footer className="flex items-center justify-between gap-2 border-t border-border p-3">
            <Button
              variant="outline"
              aria-label={t.citation.prevAria}
              disabled={index === 0}
              onClick={() => onNavigate(index - 1)}
            >
              {t.citation.prev}
            </Button>
            <span className="text-xs text-muted-foreground">
              {index + 1} / {citations.length}
            </span>
            <Button
              variant="outline"
              aria-label={t.citation.nextAria}
              disabled={index === citations.length - 1}
              onClick={() => onNavigate(index + 1)}
            >
              {t.citation.next}
            </Button>
          </footer>
        )}
      </aside>
    </>
  )
}
