import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MessageView } from './MessageView'

afterEach(cleanup)

const human = (sources?: string[]) => (
  <ul>
    <MessageView message={{ id: 1, role: 'human', content: '¿cuántos días?', sources }} />
  </ul>
)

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
