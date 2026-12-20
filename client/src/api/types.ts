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

/**
 * Un pasaje que `buscar_documentos` devolvió en el turno. Es la única evidencia que el
 * cliente puede abrir: una referencia que no esté acá queda como texto plano.
 */
export interface Citation {
  /** Identificador corto del pasaje en el turno (`c1`, `c2`, ...). */
  id: string
  /** Nombre del archivo del que salió el fragmento. */
  source: string
  /** Versión indexada del archivo; con ella se detecta un archivo reemplazado. */
  doc_version: string | null
  /** Página del PDF; null en los DOCX. */
  page: number | null
  /** Índice del chunk dentro del archivo, si la metadata lo trae. */
  chunk_index: number | null
  /** Texto del fragmento recuperado, tal como se indexó (siempre se muestra como texto). */
  excerpt: string
}

export interface ChatResponse {
  answer: string
  thread_id: string
  document_id: string | null
  usage: Usage
  truncated: boolean
  citations: Citation[]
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
  /** Citas del turno en que se respondió; vacías (o ausentes) en los mensajes del usuario. */
  citations?: Citation[]
}

export interface DocumentList {
  sources: string[]
  /** Nombre del archivo -> versión activa; sirve para avisar que una cita quedó vieja. */
  versions?: Record<string, string | null>
}

/** Un archivo indexado: chunks escritos y, solo en PDF, qué páginas quedaron sin texto. */
export interface UploadedFile {
  name: string
  chunks: number
  /** Total de páginas del PDF; null (o ausente) en los DOCX. */
  pages_total?: number | null
  /** Páginas 1-based sin texto extraíble. */
  empty_pages?: number[]
  /** Aviso legible del backend cuando la extracción fue parcial. */
  warning?: string | null
}

export interface UploadResult {
  files: UploadedFile[]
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
      /** Pasajes recuperados en el turno: solo a esos se los puede enlazar. */
      citations: Citation[]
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

/** Un pasaje citado: id y nombre siempre; página, versión e índice pueden faltar. */
export function isCitation(v: unknown): v is Citation {
  return (
    isObject(v) &&
    isString(v.id) &&
    isString(v.source) &&
    (v.doc_version === null || v.doc_version === undefined || isString(v.doc_version)) &&
    (v.page === null || v.page === undefined || isNum(v.page)) &&
    (v.chunk_index === null || v.chunk_index === undefined || isNum(v.chunk_index)) &&
    isString(v.excerpt)
  )
}

/** Lista de citas de un turno; ausente o null se trata como turno sin búsqueda documental. */
export function isCitationList(v: unknown): v is Citation[] {
  return Array.isArray(v) && v.every(isCitation)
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
    v.every(
      (m) =>
        isObject(m) &&
        (m.role === 'human' || m.role === 'ai') &&
        isString(m.content) &&
        // Un historial sin citas (o de un servidor anterior) es válido: queda sin evidencia.
        (m.citations === undefined || m.citations === null || isCitationList(m.citations)),
    )
  )
}

export function isDocumentList(v: unknown): v is DocumentList {
  return (
    isObject(v) &&
    Array.isArray(v.sources) &&
    v.sources.every(isString) &&
    (v.versions === undefined ||
      (isObject(v.versions) &&
        Object.values(v.versions).every((version) => version === null || isString(version))))
  )
}

/** Un archivo subido: la cobertura de páginas y el aviso son opcionales (DOCX o servidor viejo). */
export function isUploadedFile(v: unknown): v is UploadedFile {
  return (
    isObject(v) &&
    isString(v.name) &&
    isNum(v.chunks) &&
    (v.pages_total === null || v.pages_total === undefined || isNum(v.pages_total)) &&
    (v.empty_pages === undefined ||
      (Array.isArray(v.empty_pages) && v.empty_pages.every(isNum))) &&
    (v.warning === null || v.warning === undefined || isString(v.warning))
  )
}

export function isUploadResult(v: unknown): v is UploadResult {
  return (
    isObject(v) &&
    Array.isArray(v.files) &&
    v.files.every(isUploadedFile) &&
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
      if (data.citations !== undefined && data.citations !== null && !isCitationList(data.citations))
        return null
      return {
        type: 'done',
        threadId: data.thread_id,
        answer: data.answer ?? null,
        documentId: data.document_id ?? null,
        usage: data.usage,
        truncated: data.truncated,
        unsourced: data.unsourced === true,
        context: data.context ?? null,
        citations: (data.citations as Citation[] | null | undefined) ?? [],
      }
    case 'error':
      return isString(data.message) ? { type: 'error', message: data.message } : null
    default:
      return null
  }
}
