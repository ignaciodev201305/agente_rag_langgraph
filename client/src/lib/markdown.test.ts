import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderMarkdown } from './markdown'

const MALICIOUS = [
  'Hola **mundo**',
  '<script>window.pwned = 1</script>',
  '<img src="x" onerror="window.pwned = 2">',
  '<p onclick="window.pwned = 3">click</p>',
  '[malo](javascript:alert(1)) y [bueno](https://example.com)',
].join('\n\n')

afterEach(() => vi.restoreAllMocks())

describe('renderMarkdown (camino de fallback con DOMPurify)', () => {
  it('conserva el formato permitido', async () => {
    const el = document.createElement('div')
    await renderMarkdown(el, 'Hola **mundo**\n\n- uno\n- dos')
    expect(el.querySelector('strong')?.textContent).toBe('mundo')
    expect(el.querySelectorAll('li')).toHaveLength(2)
  })

  it('elimina script, onerror, onclick e img', async () => {
    const el = document.createElement('div')
    await renderMarkdown(el, MALICIOUS)
    expect(el.querySelector('script')).toBeNull()
    expect(el.querySelector('img')).toBeNull()
    expect(el.innerHTML).not.toMatch(/onerror|onclick|javascript:/i)
    expect(el.textContent).toContain('Hola mundo')
  })

  it('deja solo links http(s) con rel y target seguros', async () => {
    const el = document.createElement('div')
    await renderMarkdown(el, MALICIOUS)
    const links = [...el.querySelectorAll('a')]
    const good = links.find((a) => a.getAttribute('href') === 'https://example.com')
    expect(good?.getAttribute('rel')).toBe('noopener noreferrer')
    expect(good?.getAttribute('target')).toBe('_blank')
    expect(links.every((a) => !a.getAttribute('href')?.startsWith('javascript'))).toBe(true)
  })
})

describe('renderMarkdown (camino nativo)', () => {
  it('usa setHTML con una allowlist chica cuando existe', async () => {
    const setHTML = vi.fn(function (this: Element, html: string) {
      this.textContent = html
    })
    Object.defineProperty(Element.prototype, 'setHTML', { value: setHTML, configurable: true })
    try {
      const el = document.createElement('div')
      await renderMarkdown(el, 'hola')
      expect(setHTML).toHaveBeenCalledOnce()
      const [, options] = setHTML.mock.calls[0] as unknown as [
        string,
        {
        sanitizer: { elements: string[]; attributes: string[] }
        },
      ]
      for (const tag of ['p', 'h5', 'h6', 'del', 'hr']) {
        expect(options.sanitizer.elements).toContain(tag)
      }
      expect(options.sanitizer.elements).not.toContain('script')
      expect(options.sanitizer.attributes).toEqual(['href'])
    } finally {
      delete (Element.prototype as unknown as Record<string, unknown>).setHTML
    }
  })
})
