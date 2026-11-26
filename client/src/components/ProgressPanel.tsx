// Progreso de una corrida: "Pensando…", tools activas y, en deep, subagente y lista de tareas.
import type { Todo, TodoStatus } from '@/api/types'
import { CheckIcon, SpinnerIcon } from '@/components/icons'
import { cn } from '@/lib/utils'

const TOOL_LABELS: Record<string, string> = {
  buscar_documentos: 'Buscando en tus documentos',
  buscar_web: 'Buscando en la web',
}
const SUBAGENT_LABELS: Record<string, string> = {
  investigador_docs: 'Investigador de documentos',
  investigador_web: 'Investigador web',
  redactor: 'Redactor',
}
const STATUS_LABELS: Record<TodoStatus, string> = {
  pending: 'pendiente',
  in_progress: 'en curso',
  completed: 'completada',
}

function TodoMark({ status }: { status: TodoStatus }) {
  if (status === 'completed') return <CheckIcon className="size-3.5 text-accent" />
  if (status === 'in_progress') return <SpinnerIcon className="size-3.5" />
  return <span className="size-3.5 rounded-full border border-muted-foreground/60" />
}

interface Props {
  todos: Todo[]
  activeSubagent: string | null
  activeTools: string[]
}

export function ProgressPanel({ todos, activeSubagent, activeTools }: Props) {
  const tools = [...new Set(activeTools)].map((t) => TOOL_LABELS[t] ?? t)
  return (
    <section aria-labelledby="progress-title" className="flex flex-col gap-1.5 pt-1.5">
      <h2 id="progress-title" className="shimmer w-fit text-sm font-medium">
        Pensando…
      </h2>
      {(activeSubagent || tools.length > 0) && (
        <p className="text-sm text-muted-foreground">
          {[activeSubagent && (SUBAGENT_LABELS[activeSubagent] ?? activeSubagent), ...tools]
            .filter(Boolean)
            .join(' · ')}
        </p>
      )}
      {todos.length > 0 && (
        <ul className="mt-1 flex flex-col gap-1.5 rounded-2xl border border-border p-3 text-sm">
          {todos.map((todo, i) => (
            <li
              key={i}
              className={cn(
                'flex items-start gap-2.5',
                todo.status === 'completed' && 'text-muted-foreground line-through',
              )}
            >
              <span className="mt-1 flex">
                <TodoMark status={todo.status} />
              </span>
              <span>
                {todo.content}
                <span className="sr-only"> ({STATUS_LABELS[todo.status]})</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
