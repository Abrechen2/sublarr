import { useTranslation } from 'react-i18next'
import type { ProbeState } from '@/types/wanted'

const STATE_CLASSES: Record<ProbeState, string> = {
  verified: 'border-success bg-success-bg text-success',
  analyzing: 'border-warning bg-warning-bg text-warning',
  unanalyzable: 'border-error bg-error-bg text-error',
}

interface ProbeStateChipProps {
  state: ProbeState | null | undefined
  reason: string | null | undefined
}

/** Per-row "why is this here" chip; nothing for a row the scan never classified. */
export function ProbeStateChip({ state, reason }: ProbeStateChipProps) {
  const { t } = useTranslation('library')
  if (!state) return null
  const reasonText = reason ? t(`wanted.probe.reason_${reason}`, reason) : ''
  return (
    <span
      data-testid="probe-state-chip"
      className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] font-medium ${STATE_CLASSES[state]}`}
    >
      {t(`wanted.probe.${state}`)}
      {reasonText && ` · ${reasonText}`}
    </span>
  )
}
