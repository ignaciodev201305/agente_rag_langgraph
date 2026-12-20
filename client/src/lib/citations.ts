// Citas del texto del modelo: solo se enlazan las que existen en `message.citations`, así una
// referencia inventada queda como texto plano. El texto del fragmento nunca se interpola como
// HTML: los chips se crean con textContent sobre el nodo ya saneado.
import type { Citation } from '@/api/types'

/** Atributo del chip con el id de la cita; lo lee el contenedor al hacer clic. */
export const CITATION_ATTRIBUTE = 'data-citation-id'

/** Aviso cuando la cita ya no coincide con el archivo que hoy tiene el hilo. */
export const STALE_CITATION_NOTICE =
  'Esta cita pertenece a una versión anterior o a un documento ya quitado del hilo.'

/** Etiqueta corta de una versión indexada (`0192abcd…` -> `v. 0192abcd`). */
export function versionLabel(version: string): string {
  return `v. ${version.slice(0, 8)}`
}

/** Texto de la cita tal como lo escribe el modelo: `informe.pdf, p. 3` o `informe.docx`. */
export function citationLabel(citation: Citation): string {
  return citation.page === null ? citation.source : `${citation.source}, p. ${citation.page}`
}

/** Clave de comparación: sin paréntesis, mayúsculas ni diferencias de espacios (`p.3` == `p. 3`). */
function normalizeLabel(text: string): string {
  return text
    .replace(/^\(|\)$/g, '')
    .toLowerCase()
    .replace(/\s+/g, ' ')
    .replace(/,\s*p\.?\s*/g, ', p. ')
    .trim()
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

/**
 * Expresión regular de las citas reales del turno: `(archivo.pdf, p. 3)` y `(archivo.docx)`.
 * Se arma únicamente con `citations`, así el texto que no corresponde a un pasaje recuperado
 * no puede matchear.
 */
export function citationPattern(citations: Citation[]): RegExp | null {
  const forms = new Set<string>()
  for (const citation of citations) {
    const source = escapeRegExp(citation.source)
    if (citation.page !== null) forms.add(`\\(${source},\\s*p\\.?\\s*${citation.page}\\)`)
    forms.add(`\\(${source}\\)`)
  }
  if (forms.size === 0) return null
  // Las formas con página primero: `(a.pdf, p. 3)` no debe quedar partida por `(a.pdf)`.
  const ordered = [...forms].sort((a, b) => b.length - a.length)
  return new RegExp(ordered.join('|'), 'gi')
}

/** Nodo de texto a reemplazar: el fragmento que matchea, ya resuelto a su cita. */
interface Match {
  start: number
  end: number
  citation: Citation
}

function matchesOf(text: string, pattern: RegExp, citations: Citation[]): Match[] {
  const byLabel = new Map(citations.map((c) => [normalizeLabel(citationLabel(c)), c]))
  const found: Match[] = []
  for (const match of text.matchAll(pattern)) {
    const citation = byLabel.get(normalizeLabel(match[0]))
    if (!citation) continue
    const start = match.index ?? 0
    found.push({ start, end: start + match[0].length, citation })
  }
  return found
}

function citationChip(doc: Document, citation: Citation, text: string): HTMLButtonElement {
  const button = doc.createElement('button')
  button.type = 'button'
  button.className = 'citation-chip'
  button.setAttribute(CITATION_ATTRIBUTE, citation.id)
  button.title = `Ver el fragmento citado de ${citation.source}`
  button.setAttribute(
    'aria-label',
    citation.page === null
      ? `Ver el fragmento de ${citation.source}`
      : `Ver el fragmento de ${citation.source}, página ${citation.page}`,
  )
  button.textContent = text
  return button
}

/**
 * Reemplaza en `root` (HTML ya saneado) las citas que existen en el turno por botones.
 *
 * Recorre los nodos de texto, así el markdown sigue intacto alrededor; no toca lo que está
 * dentro de links ni de bloques de código, donde un botón anidado no tendría sentido.
 */
export function highlightCitations(root: Element, citations: Citation[]): void {
  const pattern = citationPattern(citations)
  if (!pattern) return
  const doc = root.ownerDocument
  const probe = new RegExp(pattern.source, 'i')
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      const parent = node.parentElement
      if (!parent || parent.closest('a, code, pre, button')) return NodeFilter.FILTER_REJECT
      return probe.test(node.nodeValue ?? '') ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT
    },
  })
  const nodes: Text[] = []
  while (walker.nextNode()) nodes.push(walker.currentNode as Text)
  for (const node of nodes) {
    const text = node.nodeValue ?? ''
    const matches = matchesOf(text, pattern, citations)
    if (matches.length === 0) continue
    const fragment = doc.createDocumentFragment()
    let cursor = 0
    for (const match of matches) {
      if (match.start > cursor) fragment.append(text.slice(cursor, match.start))
      fragment.append(citationChip(doc, match.citation, text.slice(match.start, match.end)))
      cursor = match.end
    }
    if (cursor < text.length) fragment.append(text.slice(cursor))
    node.replaceWith(fragment)
  }
}

/**
 * La cita quedó vieja si su archivo ya no está en el hilo o si hoy tiene otra versión.
 *
 * `known` es false mientras el cliente todavía no sabe qué archivos tiene el hilo: en ese
 * caso no se avisa nada (mejor no avisar que avisar de más).
 */
export function isStaleCitation(
  citation: Citation,
  sources: string[],
  versions: Record<string, string | null>,
  known = true,
): boolean {
  if (!known) return false
  if (!sources.includes(citation.source)) return true
  const current = versions[citation.source]
  return Boolean(current && citation.doc_version && current !== citation.doc_version)
}
