import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useDocuments } from './useDocuments'

vi.mock('@/api/client', () => ({
  listDocuments: vi.fn(),
  uploadDocuments: vi.fn(),
  deleteDocument: vi.fn(),
}))

const { listDocuments, uploadDocuments, deleteDocument } = await import('@/api/client')

beforeEach(() => vi.clearAllMocks())

const open = async (threadId = 't1') => {
  const hook = renderHook(() => useDocuments(threadId, () => threadId))
  await waitFor(() => expect(hook.result.current.sources.length).toBeGreaterThan(0))
  return hook
}

describe('useDocuments: selección de archivos para la pregunta', () => {
  it('al borrar el archivo elegido se limpia de la selección', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['propuesta_a.pdf', 'propuesta_b.pdf'] })
    const { result } = await open()

    act(() => result.current.toggle('propuesta_b.pdf'))
    expect(result.current.selectedSources).toEqual(['propuesta_a.pdf'])
    expect(result.current.scope).toEqual(['propuesta_a.pdf'])

    vi.mocked(listDocuments).mockResolvedValue({ sources: ['propuesta_b.pdf'] })
    await act(async () => {
      await result.current.remove('propuesta_a.pdf')
    })

    expect(deleteDocument).toHaveBeenCalledWith('t1', 'propuesta_a.pdf')
    expect(result.current.sources).toEqual(['propuesta_b.pdf'])
    expect(result.current.selectedSources).toEqual(['propuesta_b.pdf'])
    // Queda un solo archivo: ya es "todos" y no se manda filtro.
    expect(result.current.scope).toBeUndefined()
  })

  it('al cambiar de conversación la selección vuelve a todos', async () => {
    vi.mocked(listDocuments).mockImplementation((id) =>
      Promise.resolve({ sources: id === 't1' ? ['a.pdf', 'b.pdf'] : ['c.pdf', 'd.pdf'] }),
    )
    const { result, rerender } = renderHook(({ id }) => useDocuments(id, () => id), {
      initialProps: { id: 't1' },
    })
    await waitFor(() => expect(result.current.sources).toEqual(['a.pdf', 'b.pdf']))
    act(() => result.current.toggle('b.pdf'))
    expect(result.current.scope).toEqual(['a.pdf'])

    rerender({ id: 't2' })
    await waitFor(() => expect(result.current.sources).toEqual(['c.pdf', 'd.pdf']))
    expect(result.current.selectedSources).toEqual(['c.pdf', 'd.pdf'])
    expect(result.current.scope).toBeUndefined()
  })

  it('un archivo nuevo se incluye por defecto y respeta las exclusiones', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf', 'b.pdf'] })
    const { result } = await open()
    act(() => result.current.toggle('b.pdf'))
    expect(result.current.scope).toEqual(['a.pdf'])

    vi.mocked(uploadDocuments).mockResolvedValue({
      files: [{ name: 'c.pdf', chunks: 2 }],
      rejected: [],
    })
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf', 'b.pdf', 'c.pdf'] })
    await act(async () => {
      await result.current.attach([new File(['x'], 'c.pdf')])
    })

    // El recién subido entra en el alcance; b.pdf sigue excluido a mano.
    expect(result.current.selectedSources).toEqual(['a.pdf', 'c.pdf'])
    expect(result.current.scope).toEqual(['a.pdf', 'c.pdf'])
  })

  it('sin filtro manual un archivo nuevo mantiene la selección en todos', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf', 'b.pdf'] })
    const { result } = await open()
    expect(result.current.scope).toBeUndefined()

    vi.mocked(uploadDocuments).mockResolvedValue({
      files: [{ name: 'c.pdf', chunks: 2 }],
      rejected: [],
    })
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf', 'b.pdf', 'c.pdf'] })
    await act(async () => {
      await result.current.attach([new File(['x'], 'c.pdf')])
    })

    expect(result.current.selectedSources).toEqual(['a.pdf', 'b.pdf', 'c.pdf'])
    expect(result.current.scope).toBeUndefined()
  })

  it('no deja la selección vacía: deseleccionar el último vuelve a todos', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf', 'b.pdf'] })
    const { result } = await open()

    act(() => result.current.toggle('b.pdf'))
    act(() => result.current.toggle('a.pdf'))
    expect(result.current.selectedSources).toEqual(['a.pdf', 'b.pdf'])
    expect(result.current.scope).toBeUndefined()
  })
})

const CONTRATO = {
  name: 'contrato.pdf',
  chunks: 8,
  pages_total: 10,
  empty_pages: [4, 7],
  warning: 'Se extrajo texto de 8 de 10 páginas. Sin texto extraíble en las páginas 4 y 7.',
}
const AVISO = `contrato.pdf: ${CONTRATO.warning}`

describe('useDocuments: avisos de cobertura de páginas', () => {
  it('un PDF con extracción parcial deja un aviso y no un error', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['contrato.pdf'] })
    const { result } = await open()
    vi.mocked(uploadDocuments).mockResolvedValue({ files: [CONTRATO], rejected: [] })
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['contrato.pdf', 'anexo.pdf'] })

    await act(async () => {
      await result.current.attach([new File(['x'], 'contrato.pdf')])
    })

    expect(result.current.errors).toEqual([])
    expect(result.current.warnings).toEqual([AVISO])
    // El archivo quedó adjunto: el aviso no impide seguir consultándolo.
    expect(result.current.sources).toEqual(['contrato.pdf', 'anexo.pdf'])
    expect(result.current.selectedSources).toEqual(['contrato.pdf', 'anexo.pdf'])
    expect(result.current.scope).toBeUndefined()
  })

  it('un archivo sin problemas no deja aviso', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['a.pdf'] })
    const { result } = await open()
    vi.mocked(uploadDocuments).mockResolvedValue({
      files: [{ name: 'a.pdf', chunks: 3, pages_total: 3, empty_pages: [], warning: null }],
      rejected: [],
    })

    await act(async () => {
      await result.current.attach([new File(['x'], 'a.pdf')])
    })

    expect(result.current.warnings).toEqual([])
  })

  it('al cambiar de conversación el aviso no se muestra', async () => {
    vi.mocked(listDocuments).mockImplementation((id) =>
      Promise.resolve({ sources: id === 't1' ? ['contrato.pdf'] : ['otro.pdf'] }),
    )
    const { result, rerender } = renderHook(({ id }) => useDocuments(id, () => id), {
      initialProps: { id: 't1' },
    })
    await waitFor(() => expect(result.current.sources).toEqual(['contrato.pdf']))
    vi.mocked(uploadDocuments).mockResolvedValue({ files: [CONTRATO], rejected: [] })
    await act(async () => {
      await result.current.attach([new File(['x'], 'contrato.pdf')])
    })
    expect(result.current.warnings).toEqual([AVISO])

    rerender({ id: 't2' })
    await waitFor(() => expect(result.current.sources).toEqual(['otro.pdf']))
    expect(result.current.warnings).toEqual([])
  })

  it('descartar el aviso y quitar el archivo lo limpian', async () => {
    vi.mocked(listDocuments).mockResolvedValue({ sources: ['contrato.pdf'] })
    const { result } = await open()
    vi.mocked(uploadDocuments).mockResolvedValue({ files: [CONTRATO], rejected: [] })
    await act(async () => {
      await result.current.attach([new File(['x'], 'contrato.pdf')])
    })
    expect(result.current.warnings).toEqual([AVISO])

    act(() => result.current.dismissWarnings())
    expect(result.current.warnings).toEqual([])

    await act(async () => {
      await result.current.attach([new File(['x'], 'contrato.pdf')])
    })
    expect(result.current.warnings).toEqual([AVISO])

    vi.mocked(listDocuments).mockResolvedValue({ sources: [] })
    await act(async () => {
      await result.current.remove('contrato.pdf')
    })
    expect(result.current.warnings).toEqual([])
  })
})
