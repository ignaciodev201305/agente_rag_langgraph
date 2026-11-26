import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { ContextMeter } from './ContextMeter'

afterEach(cleanup)

const ring = () => screen.getByRole('progressbar', { name: 'Contexto del agente' })

describe('ContextMeter', () => {
  it('no muestra nada sin datos', () => {
    const { container } = render(<ContextMeter context={null} />)
    expect(container.innerHTML).toBe('')
  })

  it('se llena contra la ventana efectiva', () => {
    render(<ContextMeter context={{ tokens: 50000, summary_at: 170000, window: 200000, model: 'm' }} />)
    expect(ring().getAttribute('value')).toBe('25')
    expect(ring().getAttribute('data-level')).toBe('ok')
    expect(ring().getAttribute('aria-valuetext')).toContain('se resume al llegar a')
  })

  it('avisa cuando se acerca y cuando ya resumió', () => {
    render(<ContextMeter context={{ tokens: 130000, summary_at: 170000, window: 200000, model: 'm' }} />)
    expect(ring().getAttribute('data-level')).toBe('warn')
    cleanup()
    render(<ContextMeter context={{ tokens: 175000, summary_at: 170000, window: 200000, model: 'm' }} />)
    expect(ring().getAttribute('data-level')).toBe('full')
    expect(ring().getAttribute('aria-valuetext')).toContain('ya se resumió')
  })
})
