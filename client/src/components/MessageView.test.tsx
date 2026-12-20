import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import type { Citation } from '@/api/types'
import type { ChatMessage } from '@/hooks/chatReducer'
import { STALE_CITATION_NOTICE } from '@/lib/citations'
import { MessageView } from './MessageView'

afterEach(cleanup)

const human = (sources?: string[]) => (
  <ul>
    <MessageView message={{ id: 1, role: 'human', content: '¿cuántos días?', sources }} />
  </ul>
)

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
  chunk_index: 1,
  excerpt: 'Cláusula de confidencialidad.',
}

function answer(content: string, citations: Citation[], extra: Partial<ChatMessage> = {}) {
  return render(
    <ul>
      <MessageView
        message={{ id: 2, role: 'ai', content, citations, ...extra }}
        sources={['informe.pdf', 'contrato.docx']}
        versions={{
          'informe.pdf': PDF.doc_version!,
          'contrato.docx': DOCX.doc_version!,
        }}
        docsKnown
      />
    </ul>,
  )
}

describe('MessageView: citas clicables', () => {
  it('una cita que coincide con el turno se vuelve un botón que abre el panel', async () => {
    answer('La propuesta ofrece (informe.pdf, p. 3).', [PDF])
    const chip = await screen.findByRole('button', {
      name: 'Ver el fragmento de informe.pdf, página 3',
    })
    fireEvent.click(chip)
    const panel = screen.getByRole('dialog')
    expect(panel.textContent).toContain('informe.pdf')
    expect(panel.textContent).toContain('Página 3')
    expect(screen.getByText(PDF.excerpt)).toBeTruthy()
    expect(screen.queryByText(STALE_CITATION_NOTICE)).toBeNull()
  })

  it('una referencia inventada por el modelo queda como texto plano', async () => {
    answer('Según (inventado.pdf, p. 9) y también (informe.pdf, p. 3).', [PDF])
    await screen.findByRole('button', { name: 'Ver el fragmento de informe.pdf, página 3' })
    // Solo hay un chip: la referencia que no salió de la búsqueda no es clicable.
    expect(screen.getAllByRole('button')).toHaveLength(2) // el chip y "Copiar respuesta"
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText(/inventado\.pdf, p\. 9/)).toBeTruthy()
  })

  it('un turno sin búsqueda documental no tiene chips', () => {
    answer('No encontré nada en los archivos.', [])
    expect(screen.queryByRole('button', { name: /^Ver el fragmento/ })).toBeNull()
  })

  it('una cita de DOCX abre el panel sin página', async () => {
    answer('Ver (contrato.docx).', [DOCX])
    fireEvent.click(await screen.findByRole('button', { name: 'Ver el fragmento de contrato.docx' }))
    const panel = screen.getByRole('dialog')
    expect(panel.textContent).toContain('contrato.docx')
    expect(panel.textContent).not.toContain('Página')
    expect(screen.getByText('v. 0192abcd')).toBeTruthy()
    expect(screen.getByText(DOCX.excerpt)).toBeTruthy()
  })

  it('una cita de un archivo quitado del hilo avisa sin romper la vista', async () => {
    render(
      <ul>
        <MessageView
          message={{ id: 2, role: 'ai', content: '(informe.pdf, p. 3)', citations: [PDF] }}
          sources={[]}
          versions={{}}
          docsKnown
        />
      </ul>,
    )
    fireEvent.click(
      await screen.findByRole('button', { name: 'Ver el fragmento de informe.pdf, página 3' }),
    )
    expect(screen.getByText(STALE_CITATION_NOTICE)).toBeTruthy()
    expect(screen.getByText(PDF.excerpt)).toBeTruthy()
  })

  it('una cita de una versión anterior del archivo avisa', async () => {
    render(
      <ul>
        <MessageView
          message={{ id: 2, role: 'ai', content: '(informe.pdf, p. 3)', citations: [PDF] }}
          sources={['informe.pdf']}
          versions={{ 'informe.pdf': '0192ffff-nueva' }}
          docsKnown
        />
      </ul>,
    )
    fireEvent.click(
      await screen.findByRole('button', { name: 'Ver el fragmento de informe.pdf, página 3' }),
    )
    expect(screen.getByText(STALE_CITATION_NOTICE)).toBeTruthy()
  })

  it('mientras no se sabe qué archivos tiene el hilo no avisa de versiones', async () => {
    render(
      <ul>
        <MessageView
          message={{ id: 2, role: 'ai', content: '(informe.pdf, p. 3)', citations: [PDF] }}
          docsKnown={false}
        />
      </ul>,
    )
    fireEvent.click(
      await screen.findByRole('button', { name: 'Ver el fragmento de informe.pdf, página 3' }),
    )
    expect(screen.queryByText(STALE_CITATION_NOTICE)).toBeNull()
  })

  it('navega entre dos citas del mismo turno', async () => {
    answer('(informe.pdf, p. 3) y (contrato.docx).', [PDF, DOCX])
    fireEvent.click(
      await screen.findByRole('button', { name: 'Ver el fragmento de informe.pdf, página 3' }),
    )
    expect(screen.getByText('1 / 2')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cita siguiente' }))
    expect(screen.getByText('2 / 2')).toBeTruthy()
    expect(screen.getByText(DOCX.excerpt)).toBeTruthy()
  })
})

describe('MessageView', () => {
  it('muestra el alcance elegido junto a la pregunta', () => {
    render(human(['propuesta_a.pdf', 'propuesta_b.pdf']))
    const badge = screen.getByText('Alcance: propuesta_a.pdf, propuesta_b.pdf')
    expect(badge.getAttribute('title')).toBe('propuesta_a.pdf, propuesta_b.pdf')
  })

  it('sin filtro no muestra el badge', () => {
    render(human())
    expect(screen.queryByText(/Alcance:/)).toBeNull()
  })
})
