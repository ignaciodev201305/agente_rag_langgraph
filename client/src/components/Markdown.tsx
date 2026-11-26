// Markdown del modelo, saneado, en un nodo que React no gestiona (nunca dangerouslySetInnerHTML).
import { useEffect, useRef } from 'react'
import { renderMarkdown } from '@/lib/markdown'

export function Markdown({ text }: { text: string }) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    // El fallback es async: si llega otro texto antes, se descarta el render viejo.
    let stale = false
    const target = el.ownerDocument.createElement('div')
    void renderMarkdown(target, text).then(() => {
      if (!stale) el.replaceChildren(...target.childNodes)
    })
    return () => {
      stale = true
    }
  }, [text])
  return <div ref={ref} className="markdown" />
}
