import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useDocuments } from '@/hooks/useDocuments'
import { Composer } from './Composer'

vi.mock('@/api/client', () => ({
  listDocuments: vi.fn(),
  uploadDocuments: vi.fn(),
  deleteDocument: vi.fn(),
}))

const { listDocuments } = await import('@/api/client')

afterEach(cleanup)
beforeEach(() => vi.clearAllMocks())

const SOURCES = ['propuesta_a.pdf', 'propuesta_b.pdf']

/** Composer real con la selección de adjuntos real (`useDocuments`). */
function Harness({ onSend }: { onSend: (query: string, sources?: string[]) => void }) {
  const docs = useDocuments('t1', () => 't1')
  return (
    <Composer
      mode="fast"
      onModeChange={() => undefined}
      streaming={false}
      docs={docs}
      onSend={onSend}
      onAbort={() => undefined}
    />
  )
}

async function renderHarness(onSend: (query: string, sources?: string[]) => void) {
  vi.mocked(listDocuments).mockResolvedValue({ sources: SOURCES })
  render(<Harness onSend={onSend} />)
  await screen.findByRole('button', { name: 'Buscar en propuesta_a.pdf' })
}

const ask = (text: string) => {
  fireEvent.change(screen.getByLabelText('Escribí tu pregunta'), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: 'Enviar' }))
}

describe('Composer con selección de documentos', () => {
  it('envía solo los archivos elegidos', async () => {
    const onSend = vi.fn()
    await renderHarness(onSend)

    const chipB = screen.getByRole('button', { name: 'Buscar en propuesta_b.pdf' })
    expect(chipB.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(chipB)
    expect(chipB.getAttribute('aria-pressed')).toBe('false')

    ask('¿cuántos días de soporte?')
    expect(onSend).toHaveBeenCalledWith('¿cuántos días de soporte?', ['propuesta_a.pdf'])
  })

  it('con todos elegidos no manda filtro y "Todos" lo restablece', async () => {
    const onSend = vi.fn()
    await renderHarness(onSend)

    fireEvent.click(screen.getByRole('button', { name: 'Buscar en propuesta_b.pdf' }))
    const all = screen.getByRole('button', { name: 'Todos los archivos' })
    expect(all.getAttribute('aria-pressed')).toBe('false')
    fireEvent.click(all)
    expect(all.getAttribute('aria-pressed')).toBe('true')

    ask('resumí todo')
    expect(onSend).toHaveBeenCalledWith('resumí todo', undefined)
  })

  it('con un solo archivo no se puede togglear la búsqueda', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['propuesta_a.pdf'] })
    render(<Harness onSend={vi.fn()} />)
    const chip = await screen.findByRole('button', { name: 'Buscar en propuesta_a.pdf' })
    expect(chip.hasAttribute('aria-pressed')).toBe(false)
    expect(chip.hasAttribute('disabled')).toBe(true)
    expect(screen.queryByRole('button', { name: 'Todos los archivos' })).toBeNull()
  })
})
