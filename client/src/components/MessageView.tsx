// Un mensaje del chat: burbuja con texto plano del usuario o markdown saneado del modelo.
import { useEffect, useRef, useState } from 'react'
import { generatedDocumentUrl } from '@/api/client'
import { CitationDrawer } from '@/components/CitationDrawer'
import { CheckIcon, CopyIcon, DownloadIcon, FileIcon, SparkleIcon } from '@/components/icons'
import { Markdown } from '@/components/Markdown'
import { Button } from '@/components/ui/button'
import type { ChatMessage } from '@/hooks/chatReducer'
import { useI18n } from '@/i18n/I18nProvider'

/** Avatar del agente, compartido con la respuesta en curso y el progreso. */
export function AgentAvatar() {
  return (
    <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-full border border-border bg-surface">
      <SparkleIcon className="size-4 text-accent" />
    </span>
  )
}

function CopyButton({ text }: { text: string }) {
  const { t } = useI18n()
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const id = setTimeout(() => setCopied(false), 1800)
    return () => clearTimeout(id)
  }, [copied])
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={copied ? t.message.copiedAria : t.message.copyAria}
      title={copied ? t.message.copied : t.message.copy}
      onClick={() => void navigator.clipboard?.writeText(text).then(() => setCopied(true))}
      className="text-muted-foreground hover:text-foreground"
    >
      {copied ? <CheckIcon /> : <CopyIcon />}
    </Button>
  )
}

interface MessageViewProps {
  message: ChatMessage
  /** Archivos del hilo y su versión activa: sirven para avisar de una cita desactualizada. */
  sources?: string[]
  versions?: Record<string, string | null>
  /** false mientras no se sabe qué archivos tiene el hilo: el panel no avisa de versiones. */
  docsKnown?: boolean
}

export function MessageView({
  message,
  sources = [],
  versions = {},
  docsKnown = true,
}: MessageViewProps) {
  const { t } = useI18n()
  const [openCitation, setOpenCitation] = useState<number | null>(null)
  // Chip que abrió el panel: al cerrarlo, el foco vuelve ahí.
  const triggerRef = useRef<HTMLElement | null>(null)
  // Referencia estable (la del mensaje): el markdown no se vuelve a resaltar en cada render.
  const citations = message.citations

  function openCitationAt(citationId: string, trigger: HTMLElement) {
    const index = citations?.findIndex((citation) => citation.id === citationId) ?? -1
    if (index === -1) return
    triggerRef.current = trigger
    setOpenCitation(index)
  }

  function closeCitation() {
    setOpenCitation(null)
    triggerRef.current?.focus()
    triggerRef.current = null
  }

  if (message.role === 'human') {
    return (
      <li className="flex flex-col items-end gap-1">
        <p className="max-w-[85%] rounded-3xl bg-muted px-4 py-2.5 whitespace-pre-wrap [overflow-wrap:anywhere]">
          <span className="sr-only">{t.message.youPrefix}</span>
          {message.content}
        </p>
        {message.sources && message.sources.length > 0 && (
          <p
            className="max-w-[85%] truncate px-2 text-xs text-muted-foreground"
            title={message.sources.join(', ')}
          >
            {t.message.scopePrefix}
            {message.sources.join(', ')}
          </p>
        )}
      </li>
    )
  }
  const { usage } = message
  const costFormat = new Intl.NumberFormat(t.numberLocale, {
    minimumFractionDigits: 4,
    maximumFractionDigits: 6,
  })
  return (
    <li className="flex gap-3">
      <AgentAvatar />
      <div className="min-w-0 flex-1 pt-1">
        <span className="sr-only">{t.message.agentPrefix}</span>
        <Markdown
          text={message.content}
          citations={citations}
          onCitationClick={openCitationAt}
        />
        {message.incomplete && (
          <p className="mt-3 text-sm text-muted-foreground">{t.message.incomplete}</p>
        )}
        {message.truncated && (
          <p className="mt-3 rounded-xl border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive">
            {t.message.truncated}
          </p>
        )}
        {message.unsourced && (
          <p className="mt-3 text-sm text-muted-foreground">{t.message.unsourced}</p>
        )}
        {message.documentId && (
          <a
            href={generatedDocumentUrl(message.documentId)}
            className="mt-4 flex max-w-sm items-center gap-3 rounded-2xl border border-border bg-surface p-3 transition-colors hover:bg-muted"
          >
            <span className="grid size-10 place-items-center rounded-xl bg-accent/15 text-accent">
              <FileIcon className="size-5" />
            </span>
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="text-sm font-medium">{t.message.downloadReport}</span>
              <span className="text-xs text-muted-foreground">{t.message.wordDocument}</span>
            </span>
            <DownloadIcon className="size-5 text-muted-foreground" />
          </a>
        )}
        <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
          <CopyButton text={message.content} />
          {usage && (
            <span>
              {t.message.costLabel(costFormat.format(usage.cost_usd), usage.tokens, usage.searches)}
            </span>
          )}
        </div>
        {openCitation !== null && citations && (
          <CitationDrawer
            citations={citations}
            index={openCitation}
            onNavigate={setOpenCitation}
            onClose={closeCitation}
            sources={sources}
            versions={versions}
            known={docsKnown}
          />
        )}
      </div>
    </li>
  )
}
