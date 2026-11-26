// Indicador de cuánto contexto usó el agente: anillo contra la ventana efectiva y texto corto.
import type { CSSProperties } from 'react'
import type { ContextUsage } from '@/api/types'

const compact = new Intl.NumberFormat('es-AR', { notation: 'compact', maximumFractionDigits: 1 })
const full = new Intl.NumberFormat('es-AR')

/** Nivel del anillo: verde, amarillo desde el 60 % y rojo al llegar al punto de resumen. */
function levelOf(context: ContextUsage, percent: number): 'ok' | 'warn' | 'full' {
  if (context.tokens >= context.summary_at) return 'full'
  if (percent >= 60) return 'warn'
  return 'ok'
}

/** Descripción completa para el tooltip y los lectores de pantalla. */
export function describeContext(context: ContextUsage): string {
  const parts = [
    `${full.format(context.tokens)} de ${full.format(context.window)} tokens de contexto`,
    `el historial se resume al llegar a ${full.format(context.summary_at)}`,
  ]
  if (context.tokens >= context.summary_at) {
    parts.push('ya se resumió el historial anterior (se conservan los últimos mensajes)')
  }
  return parts.join(' · ')
}

export function ContextMeter({ context }: { context: ContextUsage | null }) {
  if (!context || context.tokens <= 0 || context.window <= 0) return null
  const percent = Math.min(100, Math.round((context.tokens / context.window) * 100))
  const description = describeContext(context)
  return (
    <div className="flex items-center gap-1.5 px-2 text-xs text-muted-foreground" title={description}>
      <progress
        className="context-ring"
        value={percent}
        max={100}
        aria-label="Contexto del agente"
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
