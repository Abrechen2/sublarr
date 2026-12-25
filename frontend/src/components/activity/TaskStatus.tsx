import { useTranslation } from 'react-i18next'

interface Props {
  loading?: boolean
  error?: boolean
  partial?: boolean
  empty?: string
}

/** Preserve known rows during a failed refresh, without claiming the server is idle. */
export function TaskStatus({ loading, error, partial, empty }: Props) {
  const { t } = useTranslation('activity')
  const warning = error || partial
  const label = loading ? t('now.loading') : error ? t('now.unavailable') : partial ? t('now.partial') : empty
  if (!label) return null
  return <p role="status" className={warning ? 'text-sm text-warning' : 'text-sm text-muted'}>{label}</p>
}
