import { useTranslation } from 'react-i18next'
import { useInstances } from '@/hooks/useApi'

interface InstanceSwitchProps {
  kind: 'sonarr' | 'radarr'
  /** The selected instance name; null is the default (first configured) one. */
  value: string | null
  /** Called with the chosen name, or null when the default instance is chosen. */
  onChange: (instance: string | null) => void
}

/**
 * Picks the Sonarr or Radarr instance whose titles are listed (ids repeat across
 * instances, #69). Renders nothing unless the kind has more than one instance, so a
 * single-instance install looks exactly as before.
 */
export function InstanceSwitch({ kind, value, onChange }: InstanceSwitchProps) {
  const { t } = useTranslation('library')
  const { data } = useInstances()
  const names = data?.[kind] ?? []
  if (names.length <= 1) return null

  const fallback = data?.default[kind] ?? names[0]
  return (
    <select
      data-testid={`instance-switch-${kind}`}
      aria-label={t(`instance_switch.${kind}`)}
      value={value && names.includes(value) ? value : fallback}
      onChange={(e) => onChange(e.target.value === fallback ? null : e.target.value)}
      className="px-2 py-1.5 rounded-md text-xs bg-surface border border-border text-secondary"
    >
      {names.map((name) => (
        <option key={name} value={name}>{name}</option>
      ))}
    </select>
  )
}
