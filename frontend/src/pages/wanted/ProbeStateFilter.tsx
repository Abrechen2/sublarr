import { useTranslation } from 'react-i18next'
import { PROBE_FILTER_STATES, type ProbeFilterState } from '@/types/wanted'

interface ProbeStateFilterProps {
  /** Per-state counts from GET /wanted/summary (by_probe_state). */
  counts: Partial<Record<ProbeFilterState, number>>
  active: ProbeFilterState | undefined
  onChange: (state: ProbeFilterState | undefined) => void
}

export function ProbeStateFilter({ counts, active, onChange }: ProbeStateFilterProps) {
  const { t } = useTranslation('library')
  return (
    <div data-testid="wanted-filter-probe" className="flex flex-wrap gap-1.5">
      {PROBE_FILTER_STATES.map((state) => {
        const isActive = active === state
        return (
          <button
            key={state}
            onClick={() => { onChange(isActive ? undefined : state) }}
            className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-all duration-150 ${
              isActive
                ? 'border-accent-dim bg-accent-bg text-accent'
                : 'border-border bg-surface text-secondary'
            }`}
          >
            {t(`wanted.probe.${state}`)} ({counts[state] ?? 0})
          </button>
        )
      })}
    </div>
  )
}
