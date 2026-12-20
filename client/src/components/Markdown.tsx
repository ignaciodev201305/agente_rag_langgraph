// Markdown del modelo, saneado, en un nodo que React no gestiona (nunca dangerouslySetInnerHTML).
import { useEffect, useRef, type MouseEvent } from 'react'
import type { Citation } from '@/api/types'
import { CITATION_ATTRIBUTE, highlightCitations } from '@/lib/citations'
import { renderMarkdown } from '@/lib/markdown'

interface Props {
  text: string
  /** Pasajes del turno: solo las citas que coincidan con uno de ellos se vuelven clicables. */
  citations?: Citation[]
  onCitationClick?: (citationId: string, trigger: HTMLElement) => void
}

export function Markdown({ text, citations, onCitationClick }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    // El fallback es async: si llega otro texto antes, se descarta el render viejo.
    let stale = false
    const target = el.ownerDocument.createElement('div')
    void renderMarkdown(target, text).then(() => {
      if (stale) return
      if (citations && citations.length > 0) highlightCitations(target, citations)
      el.replaceChildren(...target.childNodes)
    })
    return () => {
      stale = true
    }
  }, [text, citations])

  function handleClick(event: MouseEvent<HTMLDivElement>) {
    if (!onCitationClick) return
    const chip = (event.target as HTMLElement | null)?.closest(`[${CITATION_ATTRIBUTE}]`)
    const citationId = chip?.getAttribute(CITATION_ATTRIBUTE)
    if (chip instanceof HTMLElement && citationId) onCitationClick(citationId, chip)
  }

  return <div ref={ref} className="markdown" onClick={handleClick} />
}
