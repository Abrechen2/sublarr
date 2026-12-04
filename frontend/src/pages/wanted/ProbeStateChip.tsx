import { useTranslation } from 'react-i18next'
import type { ProbeState } from '@/types/wanted'

const STATE_COLOR: Record<ProbeState, string> = {
  verified: 'var(--success)',
  analyzing: 'var(--warning)',
  unanalyzable: 'var(--error)',
}

interface ProbeStateChipProps {
  state: ProbeState | null | undefined
  reason: string | null | undefined
}

/** Per-row "why is this here" chip; nothing for a row the scan never classified. */
export function ProbeStateChip({ state, reason }: ProbeStateChipProps) {
  const { t } = useTranslation('library')
  if (!state) return null
  const color = STATE_COLOR[state]
  const reasonText = reason ? t(`wanted.probe.reason_${reason}`, reason) : ''
  return (
    <span
      data-testid="probe-state-chip"
      className="shrink-0 px-1.5 py-0.5 rounded text-[10px] font-medium"
      style={{
        color,
        border: `1px solid ${color}`,
        backgroundColor: `color-mix(in srgb, ${color} 8%, transparent)`,
      }}
    >
      {t(`wanted.probe.${state}`)}
      {reasonText && ` · ${reasonText}`}
    </span>
  )
}
