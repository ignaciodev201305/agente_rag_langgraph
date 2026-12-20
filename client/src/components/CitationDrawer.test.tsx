import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Citation } from '@/api/types'
import { STALE_CITATION_NOTICE } from '@/lib/citations'
import { CitationDrawer } from './CitationDrawer'

afterEach(cleanup)

const PDF: Citation = {
  id: 'c1',
  source: 'informe.pdf',
  doc_version: '0192abcd-0000-1111',
  page: 3,
  chunk_index: 0,
  excerpt: 'El plazo de entrega es de 30 días.',
}

const DOCX: Citation = {
  id: 'c2',
  source: 'contrato.docx',
  doc_version: '0192abcd-0000-2222',
  page: null,
  chunk_index: 2,
  excerpt: 'Cláusula de confidencialidad por dos años.',
}

const VERSIONS = {
  'informe.pdf': PDF.doc_version!,
  'contrato.docx': DOCX.doc_version!,
}

function open(citations: Citation[], index = 0, sources = ['informe.pdf', 'contrato.docx']) {
  const onClose = vi.fn()
  const onNavigate = vi.fn()
  render(
    <CitationDrawer
      citations={citations}
      index={index}
      onNavigate={onNavigate}
      onClose={onClose}
      sources={sources}
      versions={VERSIONS}
      known
    />,
  )
  return { onClose, onNavigate }
}

describe('CitationDrawer', () => {
  it('muestra archivo, página, versión y el texto del fragmento', () => {
    open([PDF])
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(screen.getByText('informe.pdf')).toBeTruthy()
    expect(screen.getByText('Página 3')).toBeTruthy()
    expect(screen.getByText('v. 0192abcd')).toBeTruthy()
    expect(screen.getByText(PDF.excerpt)).toBeTruthy()
    expect(screen.queryByText(STALE_CITATION_NOTICE)).toBeNull()
  })

  it('un DOCX no muestra página y sí su versión', () => {
    open([DOCX], 0, ['contrato.docx'])
    expect(screen.getByText('contrato.docx')).toBeTruthy()
    expect(screen.queryByText(/Página/)).toBeNull()
    expect(screen.getByText('v. 0192abcd')).toBeTruthy()
    expect(screen.queryByText(STALE_CITATION_NOTICE)).toBeNull()
  })

  it('trata el fragmento como texto plano: el HTML se muestra literal', () => {
    const evil = { ...PDF, excerpt: '<img src=x onerror="alert(1)"> y <b>negrita</b>' }
    open([evil])
    expect(screen.getByText(evil.excerpt)).toBeTruthy()
    expect(screen.getByRole('dialog').querySelector('img')).toBeNull()
    expect(screen.getByRole('dialog').querySelector('b')).toBeNull()
  })

  it('avisa cuando el archivo ya no está en el hilo', () => {
    open([PDF], 0, ['contrato.docx'])
    expect(screen.getByText(STALE_CITATION_NOTICE)).toBeTruthy()
  })

  it('avisa cuando el archivo se reemplazó por otra versión', () => {
    render(
      <CitationDrawer
        citations={[PDF]}
        index={0}
        onNavigate={vi.fn()}
        onClose={vi.fn()}
        sources={['informe.pdf']}
        versions={{ 'informe.pdf': '0192ffff-9999-8888' }}
        known
      />,
    )
    expect(screen.getByText(STALE_CITATION_NOTICE)).toBeTruthy()
  })

  it('navega entre las citas del turno con 1 / N', () => {
    const { onNavigate } = open([PDF, DOCX])
    expect(screen.getByText('1 / 2')).toBeTruthy()
    const previous = screen.getByRole('button', { name: 'Cita anterior' })
    expect(previous.hasAttribute('disabled')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Cita siguiente' }))
    expect(onNavigate).toHaveBeenCalledWith(1)
  })

  it('con una sola cita no muestra navegación', () => {
    open([PDF])
    expect(screen.queryByText('1 / 1')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Cita anterior' })).toBeNull()
  })

  it('se cierra con Esc y con el botón', () => {
    const { onClose } = open([PDF])
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(1)
    fireEvent.click(screen.getByRole('button', { name: 'Cerrar la evidencia' }))
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
