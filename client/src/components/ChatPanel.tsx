// Panel del chat: saludo inicial, conversación centrada, progreso, errores y composer.
import { useEffect, useRef, useState } from 'react'
import type { Mode } from '@/api/types'
import { Composer } from '@/components/Composer'
import { ArrowDownIcon, CloseIcon } from '@/components/icons'
import { Markdown } from '@/components/Markdown'
import { AgentAvatar, MessageView } from '@/components/MessageView'
import { ProgressPanel } from '@/components/ProgressPanel'
import { Button } from '@/components/ui/button'
import type { ChatState } from '@/hooks/chatReducer'
import type { DocumentsState } from '@/hooks/useDocuments'
import { cn } from '@/lib/utils'

const SUGGESTIONS = [
  'Resumí los archivos que adjunté',
  'Buscá en la web las novedades de LangGraph',
  '¿Qué temas cubren mis archivos?',
]

interface Props {
  state: ChatState
  loadingThread: boolean
  docs: DocumentsState
  onSend: (query: string, mode: Mode, sources?: string[]) => void
  onAbort: () => void
}

export function ChatPanel({ state, loadingThread, docs, onSend, onAbort }: Props) {
  const [mode, setMode] = useState<Mode>('fast')
  const streaming = state.status === 'streaming'
  const empty = state.messages.length === 0 && !streaming
  const scrollerRef = useRef<HTMLDivElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const [atBottom, setAtBottom] = useState(true)
  // "Pegado abajo": solo lo cambia el scroll del usuario, no el crecimiento del contenido.
  const stickRef = useRef(true)

  const scrollToEnd = () => {
    const el = scrollerRef.current
    if (el) el.scrollTop = el.scrollHeight
  }

  function handleScroll() {
    const el = scrollerRef.current
    if (!el) return
    const stick = el.scrollHeight - el.scrollTop - el.clientHeight < 96
    stickRef.current = stick
    setAtBottom(stick)
  }

  // El contenido crece con los tokens y con el markdown (que se renderiza async):
  // si el usuario estaba abajo, se lo mantiene abajo.
  useEffect(() => {
    const content = scrollerRef.current?.firstElementChild
    if (!content || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(() => {
      if (stickRef.current) scrollToEnd()
    })
    observer.observe(content)
    return () => observer.disconnect()
  }, [empty])

  // Un mensaje nuevo o un thread abierto siempre bajan.
  useEffect(() => {
    stickRef.current = true
    scrollToEnd()
  }, [state.messages.length, state.threadId])

  const send = (query: string, sources?: string[]) => onSend(query, mode, sources)

  return (
    <main className={cn('relative flex min-h-0 flex-1 flex-col', empty && 'justify-center')}>
      <div
        ref={scrollerRef}
        tabIndex={-1}
        onScroll={handleScroll}
        className={cn('overflow-y-auto', !empty && 'min-h-0 flex-1')}
      >
        {empty ? (
          <div className="mx-auto flex max-w-3xl flex-col items-center gap-3 px-4 pb-8 text-center">
            <h2 className="brand-text text-3xl font-semibold tracking-tight sm:text-4xl">
              Hola, ¿en qué te ayudo?
            </h2>
            <p className="max-w-md text-muted-foreground">
              Adjuntá PDF o DOCX con el clip y preguntá sobre ellos o sobre la web. Si querés un
              informe en DOCX, pedíselo.
            </p>
          </div>
        ) : (
          <ul className="mx-auto flex max-w-3xl flex-col gap-8 px-4 pt-6 pb-10">
            {state.messages.map((m) => (
              <MessageView
                key={m.id}
                message={m}
                sources={docs.sources}
                versions={docs.versions}
                docsKnown={docs.known}
              />
            ))}
            {streaming && (
              <li className="flex gap-3">
                <AgentAvatar />
                <div className="min-w-0 flex-1 pt-1">
                  {state.draft ? (
                    <Markdown text={state.draft} />
                  ) : (
                    <ProgressPanel
                      todos={state.todos}
                      activeSubagent={state.activeSubagent}
                      activeTools={state.activeTools}
                    />
                  )}
                </div>
              </li>
            )}
          </ul>
        )}
        <div ref={bottomRef} />
      </div>

      <div className="relative mx-auto w-full max-w-3xl px-4 pb-3">
        {!empty && !atBottom && (
          <Button
            variant="outline"
            size="icon"
            aria-label="Ir al final"
            title="Ir al final"
            onClick={() => {
              stickRef.current = true
              bottomRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
            }}
            className="absolute -top-12 left-1/2 -translate-x-1/2 rounded-full shadow-md"
          >
            <ArrowDownIcon />
          </Button>
        )}
        {state.error && (
          <p
            role="alert"
            className="mb-2 rounded-2xl border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-sm text-destructive"
          >
            {state.error}
          </p>
        )}
        {docs.errors.length > 0 && (
          <ul
            role="alert"
            className="mb-2 rounded-2xl border border-destructive/30 bg-destructive/10 px-4 py-2.5 text-sm text-destructive"
          >
            {docs.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        )}
        {/* Aviso informativo (PDF con páginas sin texto): no bloquea el envío. */}
        {docs.warnings.length > 0 && (
          <div
            role="status"
            className="mb-2 flex items-start gap-2 rounded-2xl border border-warning/40 bg-warning/10 px-4 py-2.5 text-sm text-warning"
          >
            <ul className="min-w-0 flex-1 space-y-1">
              {docs.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
            <button
              type="button"
              aria-label="Descartar aviso"
              title="Descartar aviso"
              onClick={docs.dismissWarnings}
              className="-mt-0.5 shrink-0 rounded-full p-1 opacity-70 transition-opacity hover:opacity-100"
            >
              <CloseIcon className="size-4" />
            </button>
          </div>
        )}
        {/* Una sola región polite: anuncia la respuesta terminada, no cada token. */}
        <div aria-live="polite" className="sr-only">
          {state.announcement}
        </div>
        <Composer
          mode={mode}
          onModeChange={setMode}
          streaming={streaming}
          blocked={loadingThread}
          docs={docs}
          context={state.context}
          onSend={send}
          onAbort={onAbort}
        />
        {empty ? (
          <ul className="mt-4 flex flex-wrap justify-center gap-2" aria-label="Sugerencias">
            {SUGGESTIONS.map((s) => (
              <li key={s}>
                <button
                  type="button"
                  disabled={loadingThread || docs.busy}
                  onClick={() => send(s)}
                  className="rounded-full border border-border px-4 py-2 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:opacity-50"
                >
                  {s}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-2 text-center text-xs text-muted-foreground">
            El agente puede equivocarse. Verificá la información importante.
          </p>
        )}
      </div>
    </main>
  )
}
