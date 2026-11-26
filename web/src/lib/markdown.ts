// Markdown del modelo -> HTML saneado. Sanitizer API nativo; DOMPurify (import dinámico) como fallback.
import { marked } from 'marked'

export const ALLOWED_ELEMENTS = [
  'p', 'br', 'strong', 'em', 'code', 'pre', 'ul', 'ol', 'li', 'a', 'blockquote',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'del', 'hr', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
]
export const ALLOWED_ATTRIBUTES = ['href']

let domPurifyPromise: Promise<typeof import('dompurify').default> | undefined

function loadDOMPurify() {
  domPurifyPromise ??= import('dompurify').then((mod) => mod.default)
  return domPurifyPromise
}

/** Deja solo links http(s) y los abre en pestaña nueva sin referrer ni opener. */
function hardenLinks(root: Element): void {
  for (const a of root.querySelectorAll('a')) {
    let safe = false
    try {
      const url = new URL(a.getAttribute('href') ?? '')
      safe = url.protocol === 'http:' || url.protocol === 'https:'
    } catch {
      // href relativo o inválido
    }
    if (!safe) {
      a.removeAttribute('href')
      continue
    }
    a.setAttribute('target', '_blank')
    a.setAttribute('rel', 'noopener noreferrer')
  }
}

/** Convierte markdown a HTML sin sanear (se sanea al insertarlo). */
export function markdownToHtml(markdown: string): string {
  return marked.parse(markdown, { async: false, gfm: true })
}

/** Renderiza el markdown dentro de `el` (un nodo que React no gestiona), siempre saneado. */
export async function renderMarkdown(el: Element, markdown: string): Promise<void> {
  const html = markdownToHtml(markdown)
  if ('setHTML' in Element.prototype) {
    ;(el as Element & { setHTML(html: string, options: object): void }).setHTML(html, {
      sanitizer: { elements: ALLOWED_ELEMENTS, attributes: ALLOWED_ATTRIBUTES },
    })
  } else {
    const DOMPurify = await loadDOMPurify()
    el.innerHTML = DOMPurify.sanitize(html, {
      ALLOWED_TAGS: [...ALLOWED_ELEMENTS, '#text'],
      ALLOWED_ATTR: ALLOWED_ATTRIBUTES,
      ALLOWED_URI_REGEXP: /^https?:/i,
      ALLOW_ARIA_ATTR: false,
      ALLOW_DATA_ATTR: false,
      KEEP_CONTENT: false,
    })
  }
  hardenLinks(el)
}
