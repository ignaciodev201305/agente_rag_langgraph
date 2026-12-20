import { describe, expect, it } from 'vitest'
import type { SseEvent } from '@/api/types'
import { chatReducer, initialChatState, type ChatAction, type ChatState } from './chatReducer'

const usage = { tokens: 5, searches: 0, tool_calls: 0, cost_usd: 0.01 }
const DONE = {
  type: 'done',
  threadId: 't',
  answer: null,
  documentId: null,
  usage: { tokens: 0, searches: 0, tool_calls: 0, cost_usd: 0 },
  truncated: false,
  unsourced: false,
  context: null,
  citations: [],
} as const satisfies SseEvent
const CTX = { tokens: 8400, summary_at: 170000, window: 200000, model: 'm' }
const CITATION = {
  id: 'c1',
  source: 'informe.pdf',
  doc_version: 'v1',
  page: 3,
  chunk_index: 0,
  excerpt: 'El plazo de entrega es de 30 días.',
}

function run(actions: ChatAction[], from: ChatState = initialChatState): ChatState {
  return actions.reduce(chatReducer, from)
}
const ev = (event: SseEvent): ChatAction => ({ type: 'event', event })

describe('chatReducer', () => {
  it('submit agrega el mensaje del usuario y pasa a streaming', () => {
    const s = run([{ type: 'submit', query: 'hola' }])
    expect(s.status).toBe('streaming')
    expect(s.messages).toMatchObject([{ role: 'human', content: 'hola' }])
  })

  it('submit guarda el alcance elegido en el mensaje del usuario', () => {
    const acotado = run([
      { type: 'submit', query: 'hola', sources: ['propuesta_a.pdf'] },
    ])
    expect(acotado.messages[0]).toMatchObject({
      role: 'human',
      content: 'hola',
      sources: ['propuesta_a.pdf'],
    })
    // Sin filtro no queda la clave: el mensaje se muestra sin badge.
    expect(run([{ type: 'submit', query: 'hola' }]).messages[0].sources).toBeUndefined()
  })

  it('acumula tokens y cierra con done (usage, truncated, documento y thread)', () => {
    const s = run([
      { type: 'submit', query: 'hola' },
      ev({ type: 'token', text: 'Hola ' }),
      ev({ type: 'token', text: 'mundo' }),
      ev({ ...DONE, threadId: 't1', documentId: 'd1', usage, truncated: true }),
    ])
    expect(s.status).toBe('idle')
    expect(s.draft).toBe('')
    expect(s.threadId).toBe('t1')
    expect(s.announcement).toBe('Hola mundo')
    expect(s.messages[1]).toMatchObject({
      role: 'ai',
      content: 'Hola mundo',
      usage,
      truncated: true,
      documentId: 'd1',
    })
  })

  it('guarda progress y tools activas', () => {
    const s = run([
      { type: 'submit', query: 'x' },
      ev({ type: 'progress', todos: [{ content: 'a', status: 'pending' }], activeSubagent: 'redactor' }),
      ev({ type: 'tool', name: 'buscar_web', status: 'start' }),
    ])
    expect(s.todos).toHaveLength(1)
    expect(s.activeSubagent).toBe('redactor')
    expect(s.activeTools).toEqual(['buscar_web'])
    const ended = run([ev({ type: 'tool', name: 'buscar_web', status: 'end' })], s)
    expect(ended.activeTools).toEqual([])
  })

  it('error conserva lo recibido como mensaje incompleto y muestra el error', () => {
    const s = run([
      { type: 'submit', query: 'x' },
      ev({ type: 'token', text: 'parcial' }),
      ev({ type: 'error', message: 'falló' }),
    ])
    expect(s.status).toBe('idle')
    expect(s.error).toBe('falló')
    expect(s.messages[1]).toMatchObject({ content: 'parcial', incomplete: true })
  })

  it('abort corta sin error y conserva el parcial', () => {
    const s = run([
      { type: 'submit', query: 'x' },
      ev({ type: 'token', text: 'par' }),
      { type: 'abort' },
    ])
    expect(s.status).toBe('idle')
    expect(s.error).toBeNull()
    expect(s.messages[1]).toMatchObject({ content: 'par', incomplete: true })
  })

  it('done con answer reemplaza al borrador y guarda los avisos', () => {
    const s = run([
      { type: 'submit', query: 'q' },
      ev({ type: 'token', text: 'Voy a buscar.' }),
      ev({ type: 'token', text: 'Respuesta final.' }),
      ev({ ...DONE, answer: 'Respuesta final.', unsourced: true, context: CTX }),
    ])
    expect(s.messages[1]).toMatchObject({
      content: 'Respuesta final.',
      unsourced: true,
    })
    expect(s.announcement).toBe('Respuesta final.')
    expect(s.context).toEqual(CTX)
    // Abrir otra conversación trae su contexto; reset lo limpia.
    const loaded = run([{ type: 'load', threadId: 't2', messages: [], context: CTX }])
    expect(loaded.context).toEqual(CTX)
    expect(run([{ type: 'reset' }], loaded).context).toBeNull()
  })

  it('ignora eventos fuera de una corrida', () => {
    expect(run([ev({ type: 'token', text: 'x' })])).toBe(initialChatState)
  })

  it('load reemplaza la conversación y fija el thread; reset vuelve al inicio', () => {
    const s = run([
      { type: 'load', threadId: 't9', messages: [{ role: 'human', content: 'q' }, { role: 'ai', content: 'a' }] },
    ])
    expect(s.threadId).toBe('t9')
    expect(s.messages).toHaveLength(2)
    expect(run([{ type: 'reset' }], s)).toEqual(initialChatState)
  })

  it('done guarda las citas del turno en la respuesta', () => {
    const s = run([
      { type: 'submit', query: 'hola' },
      ev({ ...DONE, answer: 'Ofrece 30 días (informe.pdf, p. 3).', citations: [CITATION] }),
    ])
    expect(s.messages[1]).toMatchObject({ citations: [CITATION] })
    // Un turno sin búsqueda documental deja la lista vacía, no la clave con basura.
    const plain = run([
      { type: 'submit', query: 'hola' },
      ev({ ...DONE, answer: 'Hola.' }),
    ])
    expect(plain.messages[1].citations).toEqual([])
  })

  it('load conserva las citas guardadas con cada respuesta', () => {
    const s = run([
      {
        type: 'load',
        threadId: 't9',
        messages: [
          { role: 'human', content: 'q' },
          { role: 'ai', content: 'a', citations: [CITATION] },
          // Un historial anterior a las citas llega sin la clave: no rompe y queda vacío.
          { role: 'ai', content: 'b' },
        ],
      },
    ])
    expect(s.messages[1].citations).toEqual([CITATION])
    expect(s.messages[2].citations).toEqual([])
  })

  it('assign da id a una conversación nueva y no pisa uno existente', () => {
    const s = run([{ type: 'assign', threadId: 'nuevo' }])
    expect(s.threadId).toBe('nuevo')
    expect(run([{ type: 'assign', threadId: 'otro' }], s).threadId).toBe('nuevo')
  })
})
