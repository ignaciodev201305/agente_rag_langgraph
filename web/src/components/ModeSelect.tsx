// Selector de modo (rápido o profundo): radios nativos con aspecto de control segmentado.
import type { ComponentType, SVGProps } from 'react'
import type { Mode } from '@/api/types'
import { BoltIcon, LayersIcon } from '@/components/icons'

const OPTIONS: {
  value: Mode
  label: string
  hint: string
  Icon: ComponentType<SVGProps<SVGSVGElement>>
}[] = [
  { value: 'fast', label: 'Rápido', hint: 'Respuesta directa', Icon: BoltIcon },
  { value: 'deep', label: 'Profundo', hint: 'Investiga a fondo con subagentes', Icon: LayersIcon },
]

interface Props {
  value: Mode
  disabled: boolean
  onChange: (mode: Mode) => void
}

export function ModeSelect({ value, disabled, onChange }: Props) {
  return (
    <fieldset className="flex items-center gap-1 disabled:opacity-50" disabled={disabled}>
      <legend className="sr-only">Modo de respuesta</legend>
      {OPTIONS.map(({ value: v, label, hint, Icon }) => (
        <label
          key={v}
          title={hint}
          className={
            'flex cursor-pointer items-center gap-1.5 rounded-full border border-transparent px-3 py-1.5 text-sm text-muted-foreground transition-colors hover:bg-muted ' +
            'has-[:checked]:border-border has-[:checked]:bg-muted has-[:checked]:text-foreground ' +
            'has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-ring'
          }
        >
          <input
            type="radio"
            name="mode"
            value={v}
            checked={value === v}
            onChange={() => onChange(v)}
            className="sr-only"
          />
          <Icon className="size-4" />
          {label}
        </label>
      ))}
    </fieldset>
  )
}
