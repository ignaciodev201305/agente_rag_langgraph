// Historial de conversaciones en un <nav>; abrir una continúa con el mismo thread_id.
import type { ThreadSummary } from '@/api/types'
import { NewChatIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n/I18nProvider'

interface Props {
  items: ThreadSummary[]
  currentId: string | null
  error: string | null
  hasMore: boolean
  onOpen: (id: string) => void
  onNew: () => void
  onLoadMore: () => void
}

export function ThreadList({ items, currentId, error, hasMore, onOpen, onNew, onLoadMore }: Props) {
  const { t } = useI18n()
  return (
    <nav aria-labelledby="history-title" className="flex min-h-0 flex-1 flex-col pb-3">
      <div className="px-3 pb-2">
        <Button variant="ghost" className="w-full justify-start px-2.5" onClick={onNew}>
          <NewChatIcon className="size-[18px]" />
          {t.sidebar.newChat}
        </Button>
      </div>
      <h2
        id="history-title"
        className="px-5 pt-3 pb-1.5 text-xs font-medium text-muted-foreground"
      >
        {t.sidebar.history}
      </h2>
      <div className="min-h-0 flex-1 overflow-y-auto px-3 pb-3">
        {error && (
          <p role="alert" className="px-2 text-sm text-destructive">
            {error}
          </p>
        )}
        {items.length === 0 && !error && (
          <p className="px-2 text-sm text-muted-foreground">{t.sidebar.noThreads}</p>
        )}
        <ul className="flex flex-col gap-0.5">
          {items.map((item) => (
            <li key={item.thread_id}>
              <button
                type="button"
                onClick={() => onOpen(item.thread_id)}
                aria-current={item.thread_id === currentId ? 'true' : undefined}
                title={new Date(item.updated_at).toLocaleString(t.numberLocale)}
                className="w-full truncate rounded-lg px-2.5 py-2 text-left text-sm transition-colors hover:bg-muted aria-[current=true]:bg-muted aria-[current=true]:font-medium"
              >
                {item.title}
              </button>
            </li>
          ))}
        </ul>
        {hasMore && (
          <Button
            variant="ghost"
            className="mt-1 w-full justify-start px-2.5 text-muted-foreground"
            onClick={onLoadMore}
          >
            {t.sidebar.loadMore}
          </Button>
        )}
      </div>
    </nav>
  )
}
