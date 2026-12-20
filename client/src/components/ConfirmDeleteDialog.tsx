// Confirmación para quitar un adjunto con <dialog> nativo: showModal(), Esc y foco los resuelve el navegador.
import { useEffect, useRef } from 'react'
import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n/I18nProvider'

interface Props {
  source: string | null
  onConfirm: (source: string) => void
  onCancel: () => void
}

export function ConfirmDeleteDialog({ source, onConfirm, onCancel }: Props) {
  const { t } = useI18n()
  const ref = useRef<HTMLDialogElement>(null)

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (source && !dialog.open) {
      dialog.showModal()
      // autofocus no actúa con el dialog cerrado: se enfoca la acción segura a mano.
      dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus()
    } else if (!source && dialog.open) dialog.close()
  }, [source])

  function handleClose() {
    const dialog = ref.current
    if (!dialog) return
    const choice = dialog.returnValue
    dialog.returnValue = '' // Esc no setea valor: evita arrastrar el anterior
    if (choice === 'delete' && source) onConfirm(source)
    else onCancel()
  }

  return (
    <dialog
      ref={ref}
      aria-labelledby="confirm-delete-title"
      onClose={handleClose}
      className="m-auto w-[min(28rem,calc(100dvw-2rem))] rounded-2xl border border-border bg-surface p-6 text-foreground shadow-xl"
    >
      <h1 id="confirm-delete-title" className="text-lg font-semibold">
        {t.deleteDialog.title}
      </h1>
      <p className="mt-2 text-sm text-muted-foreground">
        {t.deleteDialog.bodyBefore}
        <strong className="break-all">{source}</strong>
        {t.deleteDialog.bodyAfter}
      </p>
      <div className="mt-6 flex justify-end gap-2">
        <Button
          type="button"
          variant="destructive"
          onClick={() => ref.current?.close('delete')}
        >
          {t.deleteDialog.confirm}
        </Button>
        <Button
          type="button"
          variant="outline"
          data-autofocus
          onClick={() => ref.current?.close('cancel')}
        >
          {t.deleteDialog.cancel}
        </Button>
      </div>
    </dialog>
  )
}
