// Indicador de cuánto contexto usó el agente: anillo contra la ventana efectiva y texto corto.
import type { CSSProperties } from 'react'
import type { ContextUsage } from '@/api/types'
import { DICT, type Locale } from '@/i18n/dict'
import { useI18n } from '@/i18n/I18nProvider'

/** Nivel del anillo: verde, amarillo desde el 60 % y rojo al llegar al punto de resumen. */
function levelOf(context: ContextUsage, percent: number): 'ok' | 'warn' | 'full' {
  if (context.tokens >= context.summary_at) return 'full'
  if (percent >= 60) return 'warn'
  return 'ok'
}

/** Descripción completa para el tooltip y los lectores de pantalla. */
export function describeContext(context: ContextUsage, locale: Locale = 'es'): string {
  const t = DICT[locale]
  const full = new Intl.NumberFormat(t.numberLocale)
  const parts = [
    t.context.tokensOf(full.format(context.tokens), full.format(context.window)),
    t.context.summaryAt(full.format(context.summary_at)),
  ]
  if (context.tokens >= context.summary_at) {
    parts.push(t.context.summarized)
  }
  return parts.join(' · ')
}

export function ContextMeter({ context }: { context: ContextUsage | null }) {
  const { locale, t } = useI18n()
  if (!context || context.tokens <= 0 || context.window <= 0) return null
  const compact = new Intl.NumberFormat(t.numberLocale, {
    notation: 'compact',
    maximumFractionDigits: 1,
  })
  const percent = Math.min(100, Math.round((context.tokens / context.window) * 100))
  const description = describeContext(context, locale)
  return (
    <div className="flex items-center gap-1.5 px-2 text-xs text-muted-foreground" title={description}>
      <progress
        className="context-ring"
        value={percent}
        max={100}
        aria-label={t.context.ariaLabel}
        aria-valuetext={description}
        data-level={levelOf(context, percent)}
        // --value alimenta el conic-gradient; se setea desde React (no hace falta attr()).
        style={{ '--value': percent } as CSSProperties}
      />
      <span aria-hidden="true" className="hidden whitespace-nowrap sm:inline">
        {compact.format(context.tokens)} / {compact.format(context.window)}
      </span>
    </div>
  )
}
