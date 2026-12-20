import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { initialChatState } from '@/hooks/chatReducer'
import { useDocuments } from '@/hooks/useDocuments'
import { ChatPanel } from './ChatPanel'

vi.mock('@/api/client', () => ({
  listDocuments: vi.fn(),
  uploadDocuments: vi.fn(),
  deleteDocument: vi.fn(),
}))

const { listDocuments, uploadDocuments } = await import('@/api/client')

afterEach(cleanup)
beforeEach(() => vi.clearAllMocks())

const CONTRATO = {
  name: 'contrato.pdf',
  chunks: 8,
  pages_total: 10,
  empty_pages: [4, 7],
  warning: 'Se extrajo texto de 8 de 10 páginas. Sin texto extraíble en las páginas 4 y 7.',
}
const AVISO = `contrato.pdf: ${CONTRATO.warning}`

/** Panel real con los adjuntos reales (`useDocuments`) y un chat sin mensajes. */
function Harness({ onSend }: { onSend: (query: string) => void }) {
  const docs = useDocuments('t1', () => 't1')
  return (
    <ChatPanel
      state={initialChatState}
      loadingThread={false}
      docs={docs}
      onSend={(query) => onSend(query)}
      onAbort={() => undefined}
    />
  )
}

async function uploadConAviso() {
  vi.mocked(listDocuments).mockResolvedValue({ sources: ['contrato.pdf'] })
  vi.mocked(uploadDocuments).mockResolvedValue({ files: [CONTRATO], rejected: [] })
  render(<Harness onSend={vi.fn()} />)
  await screen.findByRole('button', { name: 'Buscar en contrato.pdf' })
  await act(async () => {
    fireEvent.change(screen.getByLabelText('Adjuntar PDF o DOCX'), {
      target: { files: [new File(['x'], 'contrato.pdf')] },
    })
  })
}

describe('ChatPanel: aviso de cobertura de un PDF', () => {
  it('muestra el aviso con role=status y deja preguntar igual', async () => {
    const onSend = vi.fn()
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['contrato.pdf'] })
    vi.mocked(uploadDocuments).mockResolvedValue({ files: [CONTRATO], rejected: [] })
    render(<Harness onSend={onSend} />)
    await screen.findByRole('button', { name: 'Buscar en contrato.pdf' })
    await act(async () => {
      fireEvent.change(screen.getByLabelText('Adjuntar PDF o DOCX'), {
        target: { files: [new File(['x'], 'contrato.pdf')] },
      })
    })

    const banner = await screen.findByRole('status')
    expect(banner.textContent).toContain(AVISO)
    // El aviso es informativo: la misma pantalla sigue enviando preguntas.
    expect(screen.queryByRole('alert')).toBeNull()
    fireEvent.change(screen.getByLabelText('Escribí tu pregunta'), {
      target: { value: '¿qué dice la página 3?' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Enviar' }))
    expect(onSend).toHaveBeenCalledWith('¿qué dice la página 3?')
  })

  it('el botón para descartar oculta el aviso', async () => {
    await uploadConAviso()
    expect(await screen.findByRole('status')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Descartar aviso' }))
    await waitFor(() => expect(screen.queryByRole('status')).toBeNull())
  })
})
