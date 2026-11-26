// Adjuntos de la conversación dentro del composer: botón de clip y chips con opción de quitar.
import { useRef, useState, type ChangeEvent } from 'react'
import { createPortal } from 'react-dom'
import { ConfirmDeleteDialog } from '@/components/ConfirmDeleteDialog'
import { CloseIcon, FileIcon, PaperclipIcon, SpinnerIcon } from '@/components/icons'
import { MAX_FILES, MAX_MB } from '@/lib/files'
import { cn } from '@/lib/utils'

interface ButtonProps {
  disabled: boolean
  onFiles: (files: File[]) => void
}

/** Clip que abre el selector de archivos: un <input type=file> nativo dentro de un label. */
export function AttachButton({ disabled, onFiles }: ButtonProps) {
  const inputRef = useRef<HTMLInputElement>(null)

  function handleChange(e: ChangeEvent<HTMLInputElement>) {
    onFiles(Array.from(e.target.files ?? []))
    if (inputRef.current) inputRef.current.value = ''
  }

  return (
    <label
      title={`Adjuntar PDF o DOCX (hasta ${MAX_FILES} de ${MAX_MB} MB)`}
      className={cn(
        'grid size-9 cursor-pointer place-items-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground',
        'has-[input:focus-visible]:outline-2 has-[input:focus-visible]:outline-ring',
        'has-[input:disabled]:cursor-default has-[input:disabled]:opacity-40',
      )}
    >
      <PaperclipIcon className="size-5" />
      <span className="sr-only">Adjuntar PDF o DOCX</span>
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
}

/** Chips de los archivos adjuntos; quitar uno pide confirmación. */
export function AttachmentList({ sources, busy, onRemove }: ListProps) {
  const [pending, setPending] = useState<string | null>(null)
  if (sources.length === 0 && !busy) return null
  return (
    <>
      <ul aria-label="Archivos adjuntos" className="mb-2 flex flex-wrap gap-2 px-1">
        {sources.map((s) => (
          <li
            key={s}
            className="flex max-w-60 items-center gap-2 rounded-xl border border-border bg-background py-1.5 pr-1 pl-2 text-sm"
          >
            <span className="grid size-7 shrink-0 place-items-center rounded-lg bg-accent/15 text-accent">
              <FileIcon />
            </span>
            <span className="min-w-0 flex-1 truncate" title={s}>
              {s}
            </span>
            <button
              type="button"
              aria-label={`Quitar ${s}`}
              title="Quitar"
              disabled={busy}
              onClick={() => setPending(s)}
              className="grid size-6 shrink-0 place-items-center rounded-full text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-40"
            >
              <CloseIcon className="size-3.5" />
            </button>
          </li>
        ))}
        {busy && (
          <li className="flex items-center gap-2 rounded-xl border border-dashed border-border px-3 py-1.5 text-sm text-muted-foreground">
            <SpinnerIcon />
            Procesando…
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
