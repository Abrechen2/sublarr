/**
 * How long Activity → History keeps its entries (activity_log_retention_days;
 * the activity_log_cleanup job enforces it, 0 = keep forever).
 */
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { History } from 'lucide-react'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { SettingRow } from '@/components/shared/SettingRow'
import { toast } from '@/components/shared/Toast'
import { useConfig, useUpdateConfig } from '@/hooks/useApi'

const KEY = 'activity_log_retention_days'
const DEFAULT_DAYS = '365'

export function ActionLogRetention() {
  const { t } = useTranslation('settings')
  const { data: config } = useConfig()
  const updateConfig = useUpdateConfig()
  const [days, setDays] = useState(DEFAULT_DAYS)

  const saved = (config as Record<string, unknown> | undefined)?.[KEY]
  const savedText = saved === undefined || saved === null ? DEFAULT_DAYS : String(saved)
  useEffect(() => setDays(savedText), [savedText])

  const save = () => {
    updateConfig.mutate(
      { [KEY]: days },
      {
        onSuccess: () => toast(t('setting_saved')),
        onError: () => toast(t('setting_save_failed'), 'error'),
      },
    )
  }

  return (
    <SettingsSection
      title={t('scheduler.action_log.title')}
      description={t('scheduler.action_log.description')}
      icon={<History size={16} className="text-accent" />}
    >
      <SettingRow
        label={t('scheduler.action_log.retention_days')}
        description={t('settings_fields.activity_log_retention_days')}
        htmlFor="activity-log-retention-days"
      >
        <input
          id="activity-log-retention-days"
          data-testid="activity-log-retention-days"
          type="number"
          min={0}
          max={3650}
          value={days}
          onChange={(e) => setDays(e.target.value)}
          onBlur={save}
          className="w-24 rounded-md border border-border bg-page px-3 py-2 text-[13px] text-foreground"
        />
      </SettingRow>
    </SettingsSection>
  )
}
