import { render } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConfirmDeleteDialog } from './ConfirmDeleteDialog'

afterEach(() => {
  delete (HTMLDialogElement.prototype as unknown as Record<string, unknown>).showModal
})

describe('ConfirmDeleteDialog', () => {
  it('enfoca Cancelar (la acción segura) al abrirse', () => {
    // jsdom no implementa showModal: se simula que abre el dialog.
    const showModal = vi.fn(function (this: HTMLDialogElement) {
      this.setAttribute('open', '')
    })
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
      value: showModal,
      configurable: true,
    })
    const { rerender, getByRole } = render(
      <ConfirmDeleteDialog source={null} onConfirm={vi.fn()} onCancel={vi.fn()} />,
    )
    rerender(<ConfirmDeleteDialog source="a.pdf" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(showModal).toHaveBeenCalledOnce()
    const cancel = getByRole('button', { name: 'Cancelar', hidden: true })
    expect(document.activeElement).toBe(cancel)
  })
})
