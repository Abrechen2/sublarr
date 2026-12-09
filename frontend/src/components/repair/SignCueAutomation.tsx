/**
 * The two settings of the sign-cue repair: the automatic mode (off by default; after each scan
 * the `strong` candidates go without asking, the original stays as a backup) and the list of
 * cue texts that are never taken for signs. Enabling the automatic mode goes through the danger dialog.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useConfig, useUpdateConfig } from '@/hooks/useApi'
import { toast } from '@/components/shared/Toast'
import { useDangerConfirm } from '@/components/common/useDangerConfirm'

export function SignCueAutomation() {
  const { t } = useTranslation('common')
  const { data } = useConfig()
  const update = useUpdateConfig()
  const config = (data ?? {}) as Record<string, unknown>
  const auto = config.sign_cue_auto_clean === true
  const storedKeep = String(config.sign_cue_keep_texts ?? '')
  const [keep, setKeep] = useState<string | null>(null)
  const { confirmThen, dialog } = useDangerConfirm('sign_cue_auto_clean')

  const save = (values: Record<string, unknown>, done?: () => void) =>
    update.mutate(values, {
      onSuccess: done,
      onError: () => toast(t('repair.sign_cues.setting_failed'), 'error'),
    })

  return (
    <div className="space-y-2 rounded-md border border-border bg-page p-3 text-xs">
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          checked={auto}
          disabled={update.isPending}
          onChange={() => (auto ? save({ sign_cue_auto_clean: false }) : confirmThen(() => save({ sign_cue_auto_clean: true })))}
          className="mt-0.5"
          data-testid="sign-cue-auto"
        />
        <span>
          <span className="block font-medium text-foreground">{t('repair.sign_cues.auto_label')}</span>
          <span className="block text-muted">{t('repair.sign_cues.auto_desc')}</span>
        </span>
      </label>
      <label className="block">
        <span className="block font-medium text-foreground">{t('repair.sign_cues.keep_label')}</span>
        <span className="block text-muted">{t('repair.sign_cues.keep_desc')}</span>
        <textarea
          rows={3}
          value={keep ?? storedKeep}
          onChange={(e) => setKeep(e.target.value)}
          onBlur={() => {
            if (keep === null || keep === storedKeep) return setKeep(null)
            save({ sign_cue_keep_texts: keep }, () => setKeep(null))
          }}
          maxLength={4000}
          data-testid="sign-cue-keep"
          className="mt-1 w-full rounded-md border border-border bg-page px-2 py-1 text-foreground"
        />
      </label>
      {dialog}
    </div>
  )
}
