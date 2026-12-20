import { describe, expect, it } from 'vitest'
import {
  isCitation,
  isDocumentList,
  isThreadMessages,
  isThreadPage,
  isUploadResult,
  isUsage,
  parseSseEvent,
} from './types'

const usage = { tokens: 10, searches: 1, tool_calls: 2, cost_usd: 0.5 }
const CITATION = {
  id: 'c1',
  source: 'informe.pdf',
  doc_version: 'v1',
  page: 3,
  chunk_index: 0,
  excerpt: 'Texto del fragmento',
}

describe('done con citas', () => {
  it('acepta las citas del turno y rechaza una mal formada', () => {
    const base = {
      thread_id: 't',
      usage: { tokens: 1, searches: 0, tool_calls: 0, cost_usd: 0 },
      truncated: false,
    }
    expect(parseSseEvent('done', { ...base, citations: [CITATION] })).toMatchObject({
      citations: [CITATION],
    })
    expect(parseSseEvent('done', { ...base, citations: [{ source: 'a.pdf' }] })).toBeNull()
    // Un servidor sin citas sigue siendo válido: el turno no tiene evidencia para abrir.
    expect(parseSseEvent('done', base)).toMatchObject({ citations: [] })
  })
})

describe('done con context', () => {
  it('acepta un context válido y rechaza uno mal formado', () => {
    const base = { thread_id: 't', usage: { tokens: 1, searches: 0, tool_calls: 0, cost_usd: 0 }, truncated: false }
    const context = { tokens: 10, summary_at: 170000, window: 200000, model: null }
    expect(parseSseEvent('done', { ...base, context })).toMatchObject({ context })
    expect(parseSseEvent('done', { ...base, context: { tokens: 'x' } })).toBeNull()
  })
})

describe('parseSseEvent', () => {
  it('acepta cada evento del contrato', () => {
    expect(parseSseEvent('token', { text: 'hola' })).toEqual({ type: 'token', text: 'hola' })
    expect(parseSseEvent('tool', { name: 'buscar_web', status: 'start' })).toEqual({
      type: 'tool',
      name: 'buscar_web',
      status: 'start',
    })
    expect(
      parseSseEvent('progress', {
        todos: [{ content: 'a', status: 'in_progress' }],
        active_subagent: null,
      }),
    ).toEqual({
      type: 'progress',
      todos: [{ content: 'a', status: 'in_progress' }],
      activeSubagent: null,
    })
    expect(
      parseSseEvent('done', { thread_id: 't', document_id: 'd', usage, truncated: true }),
    ).toEqual({
      type: 'done',
      threadId: 't',
      answer: null,
      documentId: 'd',
      usage,
      truncated: true,
      unsourced: false,
      context: null,
      citations: [],
    })
    expect(parseSseEvent('error', { message: 'x' })).toEqual({ type: 'error', message: 'x' })
  })

  it('rechaza payloads fuera del contrato', () => {
    expect(parseSseEvent('token', { text: 1 })).toBeNull()
    expect(parseSseEvent('token', 'texto')).toBeNull()
    expect(parseSseEvent('tool', { name: 'x', status: 'medio' })).toBeNull()
    expect(parseSseEvent('progress', { todos: [{ content: 'a', status: 'x' }], active_subagent: null })).toBeNull()
    expect(parseSseEvent('progress', { todos: [] })).toBeNull()
    expect(parseSseEvent('done', { thread_id: 't', usage: { tokens: 1 }, truncated: false })).toBeNull()
    expect(parseSseEvent('done', { thread_id: 't', usage, truncated: 'no' })).toBeNull()
    expect(parseSseEvent('otro', {})).toBeNull()
  })
})

describe('guards de respuestas JSON', () => {
  it('isUsage', () => {
    expect(isUsage(usage)).toBe(true)
    expect(isUsage({ ...usage, cost_usd: '1' })).toBe(false)
  })

  it('isThreadPage', () => {
    const item = { thread_id: 'a', title: 't', updated_at: '2026-01-01T00:00:00' }
    expect(isThreadPage({ items: [item], limit: 20, offset: 0, next_offset: null })).toBe(true)
    expect(isThreadPage({ items: [{ thread_id: 'a' }], limit: 20, offset: 0, next_offset: null })).toBe(false)
  })

  it('isThreadMessages', () => {
    expect(isThreadMessages([{ role: 'ai', content: 'x' }])).toBe(true)
    expect(isThreadMessages([{ role: 'ai', content: 'x', citations: [CITATION] }])).toBe(true)
    expect(isThreadMessages([{ role: 'ai', content: 'x', citations: [{ id: 'c1' }] }])).toBe(false)
    expect(isThreadMessages([{ role: 'tool', content: 'x' }])).toBe(false)
  })

  it('isDocumentList e isUploadResult', () => {
    expect(isDocumentList({ sources: ['a.pdf'] })).toBe(true)
    expect(isDocumentList({ sources: ['a.pdf'], versions: { 'a.pdf': 'v1' } })).toBe(true)
    expect(isDocumentList({ sources: ['a.pdf'], versions: { 'a.pdf': 1 } })).toBe(false)
    expect(isDocumentList({ sources: [1] })).toBe(false)
    expect(isUploadResult({ files: [{ name: 'a', chunks: 2 }], rejected: [] })).toBe(true)
    expect(isUploadResult({ files: [], rejected: [{ name: 'a' }] })).toBe(false)
  })

  it('isUploadResult acepta la cobertura de páginas opcional', () => {
    const partial = {
      name: 'contrato.pdf',
      chunks: 8,
      pages_total: 10,
      empty_pages: [4, 7],
      warning: 'Se extrajo texto de 8 de 10 páginas. Sin texto extraíble en las páginas 4 y 7.',
    }
    const docx = { name: 'informe.docx', chunks: 2, pages_total: null, empty_pages: [], warning: null }
    expect(isUploadResult({ files: [partial, docx], rejected: [] })).toBe(true)
    // Un servidor anterior manda los campos nuevos ausentes: sigue siendo válido.
    expect(isUploadResult({ files: [{ name: 'a.pdf', chunks: 2 }], rejected: [] })).toBe(true)
    expect(isUploadResult({ files: [{ ...partial, pages_total: '10' }], rejected: [] })).toBe(false)
    expect(isUploadResult({ files: [{ ...partial, empty_pages: ['4'] }], rejected: [] })).toBe(false)
    expect(isUploadResult({ files: [{ ...partial, empty_pages: 4 }], rejected: [] })).toBe(false)
    expect(isUploadResult({ files: [{ ...partial, warning: 7 }], rejected: [] })).toBe(false)
  })

  it('isCitation', () => {
    expect(isCitation(CITATION)).toBe(true)
    // DOCX: sin página ni índice.
    expect(isCitation({ ...CITATION, page: null, doc_version: null, chunk_index: null })).toBe(true)
    expect(isCitation({ ...CITATION, id: 1 })).toBe(false)
    expect(isCitation({ ...CITATION, excerpt: null })).toBe(false)
  })
})
