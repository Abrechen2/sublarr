import { useTranslation } from 'react-i18next'

/**
 * Everything Sublarr can do on its own, one line each. Read-only on purpose:
 * whatever changes files is switched on in the settings, behind its warning.
 */
export const AUTOMATION_GROUPS = [
  {
    id: 'fetch',
    items: ['wanted_search', 'upgrade', 'standalone_scan', 'extract', 'translate', 'whisper', 'sync'],
  },
  { id: 'check', items: ['health', 'dubtitle', 'audits'] },
  {
    id: 'change',
    items: [
      'foreign_tracks',
      'stream_sweep',
      'audio_cleanup',
      'sidecar_rules',
      'sign_cues',
      'processing',
      'repair',
    ],
  },
] as const

export function AutomationOverview() {
  const { t } = useTranslation('onboarding')

  return (
    <section data-testid="automation-overview" className="space-y-3">
      <h3 className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>{t('automation_step.overview.title')}</h3>
      <p className="text-xs" style={{ color: 'var(--text-muted)' }}>{t('automation_step.overview.intro')}</p>
      {AUTOMATION_GROUPS.map((group) => (
        <div
          key={group.id}
          className="rounded-lg p-3"
          style={{ border: '1px solid var(--border)' }}
        >
          <h4
            className="text-xs font-semibold"
            style={{ color: group.id === 'change' ? 'var(--warning)' : 'var(--text-secondary)' }}
          >
            {t(`automation_step.overview.group.${group.id}`)}
          </h4>
          <dl className="mt-2 space-y-1.5">
            {group.items.map((item) => (
              <div key={item}>
                <dt className="text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                  {t(`automation_step.overview.${item}.name`)}
                </dt>
                <dd className="text-xs" style={{ color: 'var(--text-muted)' }}>{t(`automation_step.overview.${item}.text`)}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </section>
  )
}
