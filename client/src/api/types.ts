// Tipos del contrato de la API y guards de runtime para lo que llega por la red.

export type Mode = 'fast' | 'deep'

export interface ChatRequest {
  query: string
  mode: Mode
  thread_id?: string
  stream: boolean
  /** Archivos del hilo en los que buscar; omitido o null consulta todos. */
  sources?: string[]
}

export interface Usage {
  tokens: number
  searches: number
  tool_calls: number
  cost_usd: number
}

export interface ChatResponse {
  answer: string
  thread_id: string
  document_id: string | null
  usage: Usage
  truncated: boolean
}

export interface ThreadSummary {
  thread_id: string
  title: string
  updated_at: string
}

export interface ThreadPage {
  items: ThreadSummary[]
  limit: number
  offset: number
  next_offset: number | null
}

export interface ThreadMessage {
  role: 'human' | 'ai'
  content: string
}

export interface DocumentList {
  sources: string[]
}

export interface UploadResult {
  files: { name: string; chunks: number }[]
  rejected: { name: string; reason: string }[]
}

export type TodoStatus = 'pending' | 'in_progress' | 'completed'
export interface Todo {
  content: string
  status: TodoStatus
}

export type SseEvent =
  | { type: 'token'; text: string }
  | { type: 'progress'; todos: Todo[]; activeSubagent: string | null }
  | { type: 'tool'; name: string; status: 'start' | 'end' }
  | {
      type: 'done'
      threadId: string
      /** Respuesta tal como quedó guardada: reemplaza al texto acumulado de los tokens. */
      answer: string | null
      documentId: string | null
      usage: Usage
      truncated: boolean
      /** La respuesta no cita fuentes aunque había documentos adjuntos. */
      unsourced: boolean
      context: ContextUsage | null
    }
  | { type: 'error'; message: string }

type Obj = Record<string, unknown>

export const isObject = (v: unknown): v is Obj =>
  typeof v === 'object' && v !== null && !Array.isArray(v)
const isString = (v: unknown): v is string => typeof v === 'string'
const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** Ocupación del contexto del agente que respondió en el último turno. */
export interface ContextUsage {
  /** Pico de tokens de entrada del agente en el turno. */
  tokens: number
  /** Tokens a partir de los cuales se resume el historial. */
  summary_at: number
  /** Ventana de contexto del modelo (0 si no se conoce). */
  window: number
  model: string | null
}

export function isContextUsage(v: unknown): v is ContextUsage {
  return (
    isObject(v) &&
    isNum(v.tokens) &&
    isNum(v.summary_at) &&
    isNum(v.window) &&
    (v.model === null || v.model === undefined || isString(v.model))
  )
}

/** Respuesta de `GET /api/threads/{id}/context`: el contexto o null si no hay dato. */
export const isContextOrNull = (v: unknown): v is ContextUsage | null =>
  v === null || isContextUsage(v)

export function isUsage(v: unknown): v is Usage {
  return (
    isObject(v) && isNum(v.tokens) && isNum(v.searches) && isNum(v.tool_calls) && isNum(v.cost_usd)
  )
}

export function isTodo(v: unknown): v is Todo {
  return (
    isObject(v) &&
    isString(v.content) &&
    (v.status === 'pending' || v.status === 'in_progress' || v.status === 'completed')
  )
}

export function isThreadSummary(v: unknown): v is ThreadSummary {
  return isObject(v) && isString(v.thread_id) && isString(v.title) && isString(v.updated_at)
}

export function isThreadPage(v: unknown): v is ThreadPage {
  return (
    isObject(v) &&
    Array.isArray(v.items) &&
    v.items.every(isThreadSummary) &&
    isNum(v.limit) &&
    isNum(v.offset) &&
    (v.next_offset === null || isNum(v.next_offset))
  )
}

export function isThreadMessages(v: unknown): v is ThreadMessage[] {
  return (
    Array.isArray(v) &&
    v.every((m) => isObject(m) && (m.role === 'human' || m.role === 'ai') && isString(m.content))
  )
}

export function isDocumentList(v: unknown): v is DocumentList {
  return isObject(v) && Array.isArray(v.sources) && v.sources.every(isString)
}

export function isUploadResult(v: unknown): v is UploadResult {
  return (
    isObject(v) &&
    Array.isArray(v.files) &&
    v.files.every((f) => isObject(f) && isString(f.name) && isNum(f.chunks)) &&
    Array.isArray(v.rejected) &&
    v.rejected.every((f) => isObject(f) && isString(f.name) && isString(f.reason))
  )
}

/** Convierte el nombre y el JSON de un evento SSE en un evento tipado; null si no cumple el contrato. */
export function parseSseEvent(name: string, data: unknown): SseEvent | null {
  if (!isObject(data)) return null
  switch (name) {
    case 'token':
      return isString(data.text) ? { type: 'token', text: data.text } : null
    case 'progress':
      if (!Array.isArray(data.todos) || !data.todos.every(isTodo)) return null
      if (data.active_subagent !== null && !isString(data.active_subagent)) return null
      return { type: 'progress', todos: data.todos, activeSubagent: data.active_subagent }
    case 'tool':
      if (!isString(data.name) || (data.status !== 'start' && data.status !== 'end')) return null
      return { type: 'tool', name: data.name, status: data.status }
    case 'done':
      if (!isString(data.thread_id) || !isUsage(data.usage)) return null
      if (typeof data.truncated !== 'boolean') return null
      if (data.document_id !== undefined && !isString(data.document_id)) return null
      if (data.answer !== undefined && !isString(data.answer)) return null
      if (data.unsourced !== undefined && typeof data.unsourced !== 'boolean') return null
      if (data.context !== undefined && !isContextUsage(data.context)) return null
      return {
        type: 'done',
        threadId: data.thread_id,
        answer: data.answer ?? null,
        documentId: data.document_id ?? null,
        usage: data.usage,
        truncated: data.truncated,
        unsourced: data.unsourced === true,
        context: data.context ?? null,
      }
    case 'error':
      return isString(data.message) ? { type: 'error', message: data.message } : null
    default:
      return null
  }
}
