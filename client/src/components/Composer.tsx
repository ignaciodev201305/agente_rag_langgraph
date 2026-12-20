// Composer del chat: Enter envía, Shift+Enter hace salto de línea (seguro con IME); incluye el
// modo y los adjuntos de la conversación (clip o arrastrar y soltar).
import { useRef, useState, type DragEvent, type FormEvent, type KeyboardEvent } from 'react'
import type { ContextUsage, Mode } from '@/api/types'
import { AttachButton, AttachmentList } from '@/components/Attachments'
import { ContextMeter } from '@/components/ContextMeter'
import { ArrowUpIcon, StopIcon } from '@/components/icons'
import { ModeSelect } from '@/components/ModeSelect'
import { Button } from '@/components/ui/button'
import type { DocumentsState } from '@/hooks/useDocuments'
import { useI18n } from '@/i18n/I18nProvider'
import { cn } from '@/lib/utils'

const MAX_QUERY_CHARS = 4000

interface Props {
  mode: Mode
  onModeChange: (mode: Mode) => void
  streaming: boolean
  /** Envío deshabilitado por otra razón (por ejemplo, mientras carga un thread). */
  blocked?: boolean
  docs: DocumentsState
  /** Ocupación del contexto del agente en el último turno. */
  context?: ContextUsage | null
  /** `sources` solo viaja cuando la pregunta se acota a algunos archivos del hilo. */
  onSend: (query: string, sources?: string[]) => void
  onAbort: () => void
}

const hasFiles = (e: DragEvent) => e.dataTransfer.types.includes('Files')

export function Composer({
  mode,
  onModeChange,
  streaming,
  blocked = false,
  docs,
  context = null,
  onSend,
  onAbort,
}: Props) {
  const { t } = useI18n()
  const [text, setText] = useState('')
  const [dragging, setDragging] = useState(false)
  const formRef = useRef<HTMLFormElement>(null)
  const attachDisabled = docs.busy || blocked

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const query = text.trim()
    // No se envía mientras se indexa un adjunto: la respuesta no lo tendría en cuenta.
    if (!query || streaming || blocked || docs.busy) return
    onSend(query, docs.scope)
    setText('')
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key !== 'Enter' || e.shiftKey) return
    e.preventDefault()
    // Durante la composición de un IME, Enter confirma el carácter y no envía.
    if (e.nativeEvent.isComposing || e.keyCode === 229) return
    formRef.current?.requestSubmit()
  }

  function handleDrop(e: DragEvent<HTMLFormElement>) {
    if (!hasFiles(e)) return
    e.preventDefault()
    setDragging(false)
    if (!attachDisabled) void docs.attach(Array.from(e.dataTransfer.files))
  }

  return (
    <form
      ref={formRef}
      onSubmit={handleSubmit}
      onDragOver={(e) => {
        if (!hasFiles(e)) return
        e.preventDefault()
        setDragging(true)
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false)
      }}
      onDrop={handleDrop}
      className={cn(
        'rounded-[1.75rem] border border-border bg-surface px-3 pt-3 pb-2.5 shadow-[0_2px_12px_-4px_oklch(0%_0_0/0.12)] transition-colors focus-within:border-muted-foreground/50',
        dragging && 'border-accent bg-accent/5',
      )}
    >
      <AttachmentList
        sources={docs.sources}
        busy={docs.busy}
        onRemove={(s) => void docs.remove(s)}
        selected={docs.selectedSources}
        selectable={docs.selectable}
        onToggle={docs.toggle}
        onSelectAll={docs.selectAll}
      />
      <label htmlFor="chat-input" className="sr-only">
        {t.composer.inputLabel}
      </label>
      <textarea
        id="chat-input"
        rows={1}
        maxLength={MAX_QUERY_CHARS}
        placeholder={dragging ? t.composer.dropPlaceholder : t.composer.placeholder}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={handleKeyDown}
        className="composer-input block resize-none bg-transparent px-2 text-base leading-6 placeholder:text-muted-foreground focus-visible:outline-none"
      />
      <div className="mt-2 flex items-center justify-between gap-2">
        <div className="flex items-center gap-1">
          <AttachButton disabled={attachDisabled} onFiles={(f) => void docs.attach(f)} />
          <ModeSelect value={mode} disabled={streaming} onChange={onModeChange} />
          <ContextMeter context={context} />
        </div>
        {streaming ? (
          <Button
            size="icon"
            className="rounded-full"
            aria-label={t.composer.stop}
            title={t.composer.stop}
            onClick={onAbort}
          >
            <StopIcon className="size-5" />
          </Button>
        ) : (
          <Button
            type="submit"
            size="icon"
            className="rounded-full"
            aria-label={t.composer.send}
            title={t.composer.sendTitle}
            disabled={blocked || docs.busy || !text.trim()}
          >
            <ArrowUpIcon className="size-5" />
          </Button>
        )}
      </div>
    </form>
  )
}
