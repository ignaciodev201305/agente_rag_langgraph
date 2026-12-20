// Adjuntos de la conversación dentro del composer: botón de clip y chips con opción de quitar.
import { useRef, useState, type ChangeEvent } from 'react'
import { createPortal } from 'react-dom'
import { ConfirmDeleteDialog } from '@/components/ConfirmDeleteDialog'
import { CheckIcon, CloseIcon, FileIcon, PaperclipIcon, SpinnerIcon } from '@/components/icons'
import { useI18n } from '@/i18n/I18nProvider'
import { MAX_FILES, MAX_MB } from '@/lib/files'
import { cn } from '@/lib/utils'

interface ButtonProps {
  disabled: boolean
  onFiles: (files: File[]) => void
}

/** Clip que abre el selector de archivos: un <input type=file> nativo dentro de un label. */
export function AttachButton({ disabled, onFiles }: ButtonProps) {
  const { t } = useI18n()
  const inputRef = useRef<HTMLInputElement>(null)

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    onFiles(Array.from(e.target.files ?? []))
    if (inputRef.current) inputRef.current.value = ''
  }

  return (
    <label
      title={t.attachments.attachTitle(MAX_FILES, MAX_MB)}
      className={cn(
        'grid size-9 cursor-pointer place-items-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground',
        'has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-ring',
        'has-[input:disabled]:cursor-default has-[input:disabled]:opacity-40',
      )}
    >
      <PaperclipIcon className="size-5" />
      <span className="sr-only">{t.attachments.attachAria}</span>
      <input
        ref={inputRef}
        type="file"
        multiple
        accept=".pdf,.docx"
        disabled={disabled}
        onChange={handleChange}
        className="sr-only"
      />
    </label>
  )
}

interface ListProps {
  sources: string[]
  busy: boolean
  onRemove: (source: string) => void
  /** Archivos en los que se va a buscar; con 2 o más se pueden togglear. */
  selected: string[]
  selectable: boolean
  onToggle: (source: string) => void
  onSelectAll: () => void
}

/** Chips de los archivos adjuntos: elegir en cuáles buscar y quitar (con confirmación). */
export function AttachmentList({
  sources,
  busy,
  onRemove,
  selected,
  selectable,
  onToggle,
  onSelectAll,
}: ListProps) {
  const { t } = useI18n()
  const [pending, setPending] = useState<string | null>(null)
  if (sources.length === 0 && !busy) return null
  const allSelected = sources.every((s) => selected.includes(s))
  return (
    <>
      <ul aria-label={t.attachments.listAria} className="mb-2 flex flex-wrap gap-2 px-1">
        {selectable && (
          <li>
            <button
              type="button"
              aria-pressed={allSelected}
              aria-label={t.attachments.allAria}
              title={t.attachments.allTitle}
              disabled={busy}
              onClick={onSelectAll}
              className={cn(
                'rounded-xl border px-3 py-1.5 text-sm transition-colors disabled:opacity-40',
                allSelected
                  ? 'border-accent/50 bg-accent/10 text-foreground'
                  : 'border-dashed border-border text-muted-foreground hover:bg-muted',
              )}
            >
              {t.attachments.all}
            </button>
          </li>
        )}
        {sources.map((s) => {
          const active = !selectable || selected.includes(s)
          return (
            <li
              key={s}
              className={cn(
                'flex max-w-60 items-center gap-1 rounded-xl border py-1.5 pr-1 pl-1 text-sm transition-colors',
                active ? 'border-border bg-background' : 'border-dashed border-border bg-muted/40',
              )}
            >
              <button
                type="button"
                aria-pressed={selectable ? active : undefined}
                aria-label={t.attachments.searchIn(s)}
                title={
                  selectable
                    ? active
                      ? t.attachments.excludeFile
                      : t.attachments.includeFile
                    : s
                }
                disabled={busy || !selectable}
                onClick={() => onToggle(s)}
                className={cn(
                  'flex min-w-0 flex-1 items-center gap-2 rounded-lg px-1 py-0.5 text-left',
                  selectable && !busy && 'hover:bg-muted',
                  !active && 'text-muted-foreground',
                )}
              >
                <span
                  className={cn(
                    'grid size-7 shrink-0 place-items-center rounded-lg',
                    active ? 'bg-accent/15 text-accent' : 'bg-muted text-muted-foreground',
                  )}
                >
                  {selectable && active ? <CheckIcon className="size-3.5" /> : <FileIcon />}
                </span>
                <span className="min-w-0 flex-1 truncate" title={s}>
                  {s}
                </span>
              </button>
              <button
                type="button"
                aria-label={t.attachments.removeAria(s)}
                title={t.attachments.remove}
                disabled={busy}
                onClick={() => setPending(s)}
                className="grid size-6 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
              >
                <CloseIcon className="size-3.5" />
              </button>
            </li>
          )
        })}
        {busy && (
          <li className="flex items-center gap-2 rounded-xl border border-dashed border-border px-3 py-1.5 text-sm text-muted-foreground">
            <SpinnerIcon />
            {t.attachments.processing}
          </li>
        )}
      </ul>
      {/* Portal: el diálogo tiene su propio <form method="dialog"> y no puede quedar
          anidado dentro del form del composer. */}
      {createPortal(
        <ConfirmDeleteDialog
          source={pending}
          onConfirm={(s) => {
            setPending(null)
            onRemove(s)
          }}
          onCancel={() => setPending(null)}
        />,
        document.body,
      )}
    </>
  )
}
