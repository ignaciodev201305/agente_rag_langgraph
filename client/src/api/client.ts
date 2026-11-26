// Cliente fetch de la API: JSON, errores con mensaje en español y guards de respuesta.
import {
  isContextOrNull,
  isDocumentList,
  isThreadMessages,
  isThreadPage,
  isUploadResult,
  type ContextUsage,
  type DocumentList,
  type ThreadMessage,
  type ThreadPage,
  type UploadResult,
} from './types'

export class ApiError extends Error {
  readonly status: number
  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

const BAD_RESPONSE = 'La respuesta del servidor no tiene el formato esperado.'

/** Arma un ApiError con el `detail` del servidor si es un string; si no, un mensaje genérico. */
export async function errorFromResponse(res: Response): Promise<ApiError> {
  let detail = ''
  try {
    const body: unknown = await res.json()
    if (typeof body === 'object' && body !== null && 'detail' in body) {
      const d = (body as { detail: unknown }).detail
      if (typeof d === 'string') detail = d
    }
  } catch {
    // cuerpo vacío o no JSON
  }
  return new ApiError(res.status, detail || `Error ${res.status} del servidor.`)
}

async function request<T>(
  path: string,
  guard: (v: unknown) => v is T,
  init?: RequestInit,
): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, init)
  } catch {
    throw new ApiError(0, 'No se pudo conectar con el servidor.')
  }
  if (!res.ok) throw await errorFromResponse(res)
  const body: unknown = await res.json().catch(() => undefined)
  if (!guard(body)) throw new ApiError(res.status, BAD_RESPONSE)
  return body
}

export const listThreads = (offset = 0, limit = 20): Promise<ThreadPage> =>
  request(`/api/threads?limit=${limit}&offset=${offset}`, isThreadPage)

export const getThread = (id: string): Promise<ThreadMessage[]> =>
  request(`/api/threads/${encodeURIComponent(id)}`, isThreadMessages)

export const getThreadContext = (id: string): Promise<ContextUsage | null> =>
  request(`/api/threads/${encodeURIComponent(id)}/context`, isContextOrNull)

/** Ruta de los adjuntos de una conversación. */
const threadDocs = (threadId: string) => `/api/threads/${encodeURIComponent(threadId)}/documents`

export const listDocuments = (threadId: string): Promise<DocumentList> =>
  request(threadDocs(threadId), isDocumentList)

export function uploadDocuments(threadId: string, files: File[]): Promise<UploadResult> {
  const form = new FormData()
  for (const file of files) form.append('files', file)
  return request(threadDocs(threadId), isUploadResult, { method: 'POST', body: form })
}

export async function deleteDocument(threadId: string, source: string): Promise<void> {
  let res: Response
  try {
    res = await fetch(`${threadDocs(threadId)}/${encodeURIComponent(source)}`, {
      method: 'DELETE',
    })
  } catch {
    throw new ApiError(0, 'No se pudo conectar con el servidor.')
  }
  if (!res.ok) throw await errorFromResponse(res)
}

/** Ruta de descarga de un informe DOCX; el proxy agrega la API key. */
export const generatedDocumentUrl = (id: string): string =>
  `/api/documents/generated/${encodeURIComponent(id)}`
