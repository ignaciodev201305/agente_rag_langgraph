// Estado del chat como reducer puro: tokens, progreso, tools, cierre, error y abortar.
import type { Citation, ContextUsage, SseEvent, Todo, ThreadMessage, Usage } from '@/api/types'

export interface ChatMessage {
  id: number
  role: 'human' | 'ai'
  content: string
  usage?: Usage
  truncated?: boolean
  documentId?: string | null
  unsourced?: boolean
  /** La respuesta quedó cortada por un error o por el usuario. */
  incomplete?: boolean
  /** Archivos en los que se buscó para esta pregunta; ausente si se usaron todos. */
  sources?: string[]
  /** Pasajes recuperados en el turno: la evidencia que abre cada cita de la respuesta. */
  citations?: Citation[]
}

export interface ChatState {
  messages: ChatMessage[]
  status: 'idle' | 'streaming'
  threadId: string | null
  /** Texto de la respuesta en curso. */
  draft: string
  todos: Todo[]
  activeSubagent: string | null
  activeTools: string[]
  error: string | null
  /** Ocupación del contexto del agente en el último turno (null si no hay dato). */
  context: ContextUsage | null
  /** Texto de la última respuesta terminada, para la región aria-live. */
  announcement: string
  nextId: number
}

export type ChatAction =
  | { type: 'submit'; query: string; sources?: string[] }
  | { type: 'event'; event: SseEvent }
  | { type: 'fail'; message: string }
  | { type: 'abort' }
  | {
      type: 'load'
      threadId: string
      messages: ThreadMessage[]
      context?: ContextUsage | null
    }
  /** Da id a una conversación nueva antes del primer mensaje (para adjuntar archivos). */
  | { type: 'assign'; threadId: string }
  | { type: 'reset' }

export const initialChatState: ChatState = {
  messages: [],
  status: 'idle',
  threadId: null,
  draft: '',
  todos: [],
  activeSubagent: null,
  activeTools: [],
  error: null,
  context: null,
  announcement: '',
  nextId: 1,
}

const streamReset = (): Pick<
  ChatState,
  'status' | 'draft' | 'todos' | 'activeSubagent' | 'activeTools'
> => ({ status: 'idle', draft: '', todos: [], activeSubagent: null, activeTools: [] })

/** Cierra la corrida conservando como mensaje incompleto lo que ya llegó. */
function finishPartial(state: ChatState, error: string | null): ChatState {
  const messages = state.draft
    ? [
        ...state.messages,
        { id: state.nextId, role: 'ai' as const, content: state.draft, incomplete: true },
      ]
    : state.messages
  return {
    ...state,
    ...streamReset(),
    messages,
    error,
    nextId: state.draft ? state.nextId + 1 : state.nextId,
  }
}

function applyEvent(state: ChatState, event: SseEvent): ChatState {
  switch (event.type) {
    case 'token':
      return { ...state, draft: state.draft + event.text }
    case 'progress':
      return { ...state, todos: event.todos, activeSubagent: event.activeSubagent }
    case 'tool': {
      if (event.status === 'start') {
        return { ...state, activeTools: [...state.activeTools, event.name] }
      }
      const i = state.activeTools.indexOf(event.name)
      if (i === -1) return state
      return { ...state, activeTools: state.activeTools.filter((_, j) => j !== i) }
    }
    case 'done':
      return {
        ...state,
        ...streamReset(),
        threadId: event.threadId,
        messages: [
          ...state.messages,
          {
            id: state.nextId,
            role: 'ai',
            // El texto guardado manda: el borrador junta todas las llamadas al modelo.
            content: event.answer ?? state.draft,
            usage: event.usage,
            truncated: event.truncated,
            documentId: event.documentId,
            unsourced: event.unsourced,
            citations: event.citations,
          },
        ],
        context: event.context ?? state.context,
        announcement: event.answer ?? state.draft,
        nextId: state.nextId + 1,
      }
    case 'error':
      return finishPartial(state, event.message)
  }
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case 'submit':
      return {
        ...state,
        ...streamReset(),
        status: 'streaming',
        messages: [
          ...state.messages,
          { id: state.nextId, role: 'human', content: action.query, sources: action.sources },
        ],
        error: null,
        announcement: '',
        nextId: state.nextId + 1,
      }
    case 'event':
      return state.status === 'streaming' ? applyEvent(state, action.event) : state
    case 'fail':
      return finishPartial(state, action.message)
    case 'abort':
      return finishPartial(state, null)
    case 'load':
      return {
        ...initialChatState,
        threadId: action.threadId,
        context: action.context ?? null,
        messages: action.messages.map((m, i) => ({
          id: i + 1,
          role: m.role,
          content: m.content,
          // Las citas del turno se guardan con la respuesta: al recargar el hilo siguen ahí.
          citations: m.citations ?? [],
        })),
        nextId: action.messages.length + 1,
      }
    case 'assign':
      return state.threadId ? state : { ...state, threadId: action.threadId }
    case 'reset':
      return initialChatState
  }
}
