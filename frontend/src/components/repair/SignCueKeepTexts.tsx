/**
 * The list of cue texts the sign-cue repair never takes for signs (one per line).
 * Lives on the subtitle automation page next to the automatic-mode switch; saves on blur.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useConfig, useUpdateConfig } from '@/hooks/useApi'
import { toast } from '@/components/shared/Toast'

export function SignCueKeepTexts() {
  const { t } = useTranslation('common')
  const { data } = useConfig()
  const update = useUpdateConfig()
  const stored = String(((data ?? {}) as Record<string, unknown>).sign_cue_keep_texts ?? '')
  const [keep, setKeep] = useState<string | null>(null)

  return (
    <textarea
      dir="auto"
      rows={3}
      value={keep ?? stored}
      onChange={(e) => setKeep(e.target.value)}
      onBlur={() => {
        if (keep === null || keep === stored) return setKeep(null)
        update.mutate(
          { sign_cue_keep_texts: keep },
          {
            onSuccess: () => setKeep(null),
            onError: () => toast(t('repair.sign_cues.setting_failed'), 'error'),
          },
        )
      }}
      maxLength={4000}
      aria-label={t('repair.sign_cues.keep_label')}
      data-testid="sign-cue-keep"
      className="w-full min-w-[260px] rounded-md border border-border bg-page px-2 py-1 text-sm text-foreground"
    />
  )
}
