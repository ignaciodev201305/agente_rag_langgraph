import { describe, expect, it } from 'vitest'
import type { Citation } from '@/api/types'
import {
  CITATION_ATTRIBUTE,
  STALE_CITATION_NOTICE,
  citationLabel,
  citationPattern,
  highlightCitations,
  isStaleCitation,
  versionLabel,
} from './citations'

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
  chunk_index: 4,
  excerpt: 'Cláusula de confidencialidad.',
}

function rendered(html: string): HTMLElement {
  const el = document.createElement('div')
  el.innerHTML = html
  return el
}

function chips(root: Element): HTMLButtonElement[] {
  return [...root.querySelectorAll<HTMLButtonElement>(`button[${CITATION_ATTRIBUTE}]`)]
}

describe('etiquetas', () => {
  it('arma la etiqueta visible de PDF y DOCX', () => {
    expect(citationLabel(PDF)).toBe('informe.pdf, p. 3')
    expect(citationLabel(DOCX)).toBe('contrato.docx')
  })

  it('acorta la versión indexada', () => {
    expect(versionLabel('0192abcd-0000-1111')).toBe('v. 0192abcd')
  })
})

describe('citationPattern', () => {
  it('solo reconoce las citas del turno', () => {
    const pattern = citationPattern([PDF])!
    expect('Según el informe (informe.pdf, p. 3).'.match(pattern)).toEqual([
      '(informe.pdf, p. 3)',
    ])
    // Inventada por el modelo: otra página, otro archivo, sin paréntesis canónicos.
    expect('(informe.pdf, p. 7)'.match(pattern)).toBeNull()
    expect('(otro.pdf, p. 3)'.match(pattern)).toBeNull()
    expect('(informe.pdf, p. 3'.match(pattern)).toBeNull()
    // Tolera `p.3` sin espacio.
    expect('(informe.pdf, p.3)'.match(pattern)).not.toBeNull()
  })

  it('sin citas no hay patrón', () => {
    expect(citationPattern([])).toBeNull()
  })

  it('escapa los caracteres especiales del nombre', () => {
    const pattern = citationPattern([{ ...DOCX, source: 'a+b (final).docx' }])!
    expect('(a+b (final).docx)'.match(pattern)).not.toBeNull()
    expect('(aab (final).docx)'.match(pattern)).toBeNull()
  })
})

describe('highlightCitations', () => {
  it('convierte en botón solo las citas que existen en el turno', () => {
    const root = rendered(
      '<p>Según el informe (informe.pdf, p. 3) y otro (inventado.pdf, p. 9).</p>',
    )
    highlightCitations(root, [PDF])
    const [chip] = chips(root)
    expect(chip).toBeDefined()
    expect(chip.textContent).toBe('(informe.pdf, p. 3)')
    expect(chip.getAttribute(CITATION_ATTRIBUTE)).toBe('c1')
    expect(chip.getAttribute('aria-label')).toBe(
      'Ver el fragmento de informe.pdf, página 3',
    )
    // La referencia inventada sigue siendo texto plano, no un botón.
    expect(root.querySelectorAll('button')).toHaveLength(1)
    expect(root.textContent).toContain('(inventado.pdf, p. 9)')
  })

  it('deja intacto el markdown de alrededor y no anida chips en links ni código', () => {
    const root = rendered(
      '<p>Texto <strong>en negrita</strong>: (informe.pdf, p. 3).</p>' +
        '<p><a href="https://x.test">(informe.pdf, p. 3)</a></p>' +
        '<pre><code>(informe.pdf, p. 3)</code></pre>',
    )
    highlightCitations(root, [PDF])
    expect(root.querySelector('strong')?.textContent).toBe('en negrita')
    expect(chips(root)).toHaveLength(1)
    expect(root.querySelector('a')?.querySelector('button')).toBeNull()
    expect(root.querySelector('code')?.textContent).toBe('(informe.pdf, p. 3)')
  })

  it('no toca el texto si el turno no tiene citas', () => {
    const root = rendered('<p>Según (informe.pdf, p. 3).</p>')
    highlightCitations(root, [])
    expect(chips(root)).toHaveLength(0)
  })
})

describe('isStaleCitation', () => {
  const versions = { 'informe.pdf': PDF.doc_version! }

  it('la cita vigente no avisa nada', () => {
    expect(isStaleCitation(PDF, ['informe.pdf'], versions)).toBe(false)
  })

  it('avisa si el archivo ya no está en el hilo', () => {
    expect(isStaleCitation(PDF, [], {})).toBe(true)
    expect(isStaleCitation(PDF, ['otro.pdf'], { 'otro.pdf': 'v9' })).toBe(true)
  })

  it('avisa si el archivo se reemplazó por otra versión', () => {
    expect(isStaleCitation(PDF, ['informe.pdf'], { 'informe.pdf': 'v2' })).toBe(true)
  })

  it('mientras no se sabe qué archivos tiene el hilo no avisa', () => {
    expect(isStaleCitation(PDF, [], {}, false)).toBe(false)
  })

  it('el texto del aviso es el acordado', () => {
    expect(STALE_CITATION_NOTICE).toBe(
      'Esta cita pertenece a una versión anterior o a un documento ya quitado del hilo.',
    )
  })
})
