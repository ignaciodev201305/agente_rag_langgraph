// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { I18nProvider, useI18n } from '@/i18n/I18nProvider'

function Probe() {
  const { locale, toggleLocale, t } = useI18n()
  return (
    <div>
      <span data-testid="locale">{locale}</span>
      <span data-testid="greeting">{t.chat.greeting}</span>
      <button type="button" onClick={toggleLocale}>
        toggle
      </button>
    </div>
  )
}

beforeEach(() => {
  window.localStorage.clear()
})

afterEach(() => {
  cleanup()
})

describe('I18nProvider', () => {
  it('defaults to English and toggles to Spanish with persistence', () => {
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    )

    expect(screen.getByTestId('locale').textContent).toBe('en')
    expect(screen.getByTestId('greeting').textContent).toBe('Hi, how can I help?')
    expect(document.documentElement.lang).toBe('en')

    fireEvent.click(screen.getByRole('button', { name: 'toggle' }))

    expect(screen.getByTestId('locale').textContent).toBe('es')
    expect(screen.getByTestId('greeting').textContent).toBe('Hola, ¿en qué te ayudo?')
    expect(document.documentElement.lang).toBe('es')
    expect(window.localStorage.getItem('rag-agent-locale')).toBe('es')
  })

  it('restores saved locale from localStorage', () => {
    window.localStorage.setItem('rag-agent-locale', 'es')
    render(
      <I18nProvider>
        <Probe />
      </I18nProvider>,
    )

    expect(screen.getByTestId('locale').textContent).toBe('es')
    expect(screen.getByTestId('greeting').textContent).toBe('Hola, ¿en qué te ayudo?')
  })
})
