// Barra lateral: fija en escritorio (se puede ocultar) y drawer modal en mobile (popover manual).
import { useEffect, useRef, type ReactNode, type RefObject } from 'react'
import { CloseIcon, PanelLeftIcon, SparkleIcon } from '@/components/icons'
import { Button } from '@/components/ui/button'
import { useI18n } from '@/i18n/I18nProvider'
import { cn } from '@/lib/utils'

interface Props {
  mobile: boolean
  open: boolean
  onClose: () => void
  /** Botón que abre la barra: recupera el foco cuando el drawer se cierra. */
  triggerRef: RefObject<HTMLButtonElement | null>
  children: ReactNode
}

export function Sidebar({ mobile, open, onClose, triggerRef, children }: Props) {
  const { t } = useI18n()
  const ref = useRef<HTMLElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)

  // En mobile, abrir y cerrar es mostrar u ocultar el popover; el foco va y vuelve a mano.
  useEffect(() => {
    const el = ref.current
    if (!el || !mobile) return
    const shown = el.matches(':popover-open')
    if (open && !shown) {
      el.showPopover()
      closeRef.current?.focus()
    } else if (!open && shown) {
      el.hidePopover()
      triggerRef.current?.focus()
    }
  }, [mobile, open, triggerRef])

  // Un popover no es modal: Escape y el toque fuera del panel se manejan desde el documento.
  useEffect(() => {
    if (!mobile || !open) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    const onPointer = (e: PointerEvent) => {
      if (!ref.current?.contains(e.target as Node)) onClose()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('pointerdown', onPointer)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('pointerdown', onPointer)
    }
  }, [mobile, open, onClose])

  const drawerProps = mobile
    ? ({ popover: 'manual', role: 'dialog', 'aria-modal': open, 'aria-label': t.sidebar.menuAria } as const)
    : ({ 'aria-label': t.sidebar.sidebarAria } as const)

  return (
    <aside
      ref={ref}
      id="sidebar"
      {...drawerProps}
      className={cn(
        'sidebar h-dvh w-[260px] shrink-0 bg-sidebar',
        !mobile && 'border-r border-border',
        !mobile && !open && 'hidden',
      )}
    >
      <div className="flex h-full flex-col">
        <div className="flex h-14 items-center justify-between px-3">
          <span className="flex items-center gap-2 px-1 font-semibold">
            <SparkleIcon className="size-5 text-accent" />
            {t.appName}
          </span>
          <Button
            ref={closeRef}
            variant="ghost"
            size="icon"
            aria-label={mobile ? t.sidebar.closeMenu : t.sidebar.hideSidebar}
            title={mobile ? t.sidebar.closeMenu : t.sidebar.hideSidebar}
            onClick={onClose}
          >
            {mobile ? <CloseIcon className="size-5" /> : <PanelLeftIcon className="size-5" />}
          </Button>
        </div>
        {children}
      </div>
    </aside>
  )
}
