import { useTranslation } from 'react-i18next'
import { DangerToggle } from '@/components/common/DangerToggle'
import { Toggle } from '@/components/shared/Toggle'
import { AUTOMATION_SWITCHES, type AutomationSwitch } from './automationSwitches'

/**
 * Everything Sublarr can do on its own, one line each. What is a single setting
 * can be switched right here; whatever changes files asks with its warning first.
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

interface Props {
  values: Record<string, string>
  onChange: (key: string, value: 'true' | 'false') => void
}

export function AutomationOverview({ values, onChange }: Props) {
  const { t } = useTranslation('onboarding')

  const toggle = (item: string, setting: AutomationSwitch) => {
    const name = setting.label
      ? t(`automation_step.overview.${item}.${setting.label}`)
      : t(`automation_step.overview.${item}.name`)
    const props = {
      label: name,
      checked: values[setting.key] === 'true',
      onChange: (next: boolean) => onChange(setting.key, next ? 'true' : 'false'),
    }
    return setting.danger
      ? <DangerToggle settingKey={setting.danger} {...props} />
      : <Toggle {...props} />
  }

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
            {group.items.map((item) => {
              const switches = AUTOMATION_SWITCHES[item] ?? []
              const single = switches.length === 1 && !switches[0].label
              return (
                <div key={item}>
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <dt className="text-xs font-medium" style={{ color: 'var(--text-primary)' }}>
                        {t(`automation_step.overview.${item}.name`)}
                      </dt>
                      <dd className="text-xs" style={{ color: 'var(--text-muted)' }}>{t(`automation_step.overview.${item}.text`)}</dd>
                    </div>
                    {single && toggle(item, switches[0])}
                  </div>
                  {!single && switches.map((setting) => (
                    <div key={setting.key} className="mt-1 flex items-center justify-between gap-3 pl-3">
                      <span className="text-xs" style={{ color: 'var(--text-secondary)' }}>
                        {t(`automation_step.overview.${item}.${setting.label}`)}
                      </span>
                      {toggle(item, setting)}
                    </div>
                  ))}
                </div>
              )
            })}
          </dl>
        </div>
      ))}
    </section>
  )
}
