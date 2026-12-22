/**
 * Gate for settings that delete or rewrite library data when switched on.
 *
 * `confirmThen(apply)` opens the danger dialog; `apply` runs only after the checkbox and the
 * confirm button. Switching a setting off never goes through here.
 */
import { useCallback, useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { DangerConfirmDialog, type DangerExample } from './DangerConfirmDialog'
import { rememberAck } from '@/lib/riskAck'
import {
  loadAudioExamples,
  loadAutomationExamples,
  loadSignCueExamples,
  loadSweepExamples,
} from './dangerExamples'

/** Settings the dialog has copy for; keys under `danger.settings.<key>` in common.json. */
export const DANGER_SETTING_KEYS = [
  'embedded_sweep_allow_remove',
  'audio_cleanup_allow_remove',
  'sign_cue_auto_clean',
  'upgrade_quarantine_sidecars',
  'foreign_track_sweep_enabled',
  'cleanup_foreign_tracks_default',
  'embedded_extract_remove_from_container',
  'auto_cleanup_after_extract',
  'auto_process_hi_removal',
  'cleanup_signs_removal_level',
  'auto_process_credit_removal',
  'auto_process_common_fixes',
  'auto_repair_enabled',
  'subtitle_health_auto_fix',
  'auto_sync_after_download',
  'auto_sync_reference_repair',
  'duplicate_dialogue_mode',
] as const

export type DangerSettingKey = (typeof DANGER_SETTING_KEYS)[number]

type Loader = (t: TFunction) => Promise<DangerExample[]>

/** Settings with a read-only preview; a kind without a dry run answers empty (hint text). */
const LOADERS: Partial<Record<DangerSettingKey, Loader>> = {
  audio_cleanup_allow_remove: loadAudioExamples,
  embedded_sweep_allow_remove: loadSweepExamples,
  embedded_extract_remove_from_container: loadSweepExamples,
  foreign_track_sweep_enabled: loadSweepExamples,
  cleanup_foreign_tracks_default: loadSweepExamples,
  sign_cue_auto_clean: loadSignCueExamples,
  cleanup_signs_removal_level: loadSignCueExamples,
  // Dry run of the real function on the user's sidecars, computed by the server.
  upgrade_quarantine_sidecars: loadAutomationExamples('upgrade_quarantine_sidecars'),
  auto_cleanup_after_extract: loadAutomationExamples('auto_cleanup_after_extract'),
  auto_process_hi_removal: loadAutomationExamples('auto_process_hi_removal'),
  auto_process_credit_removal: loadAutomationExamples('auto_process_credit_removal'),
  auto_process_common_fixes: loadAutomationExamples('auto_process_common_fixes'),
  auto_repair_enabled: loadAutomationExamples('auto_repair_enabled'),
  subtitle_health_auto_fix: loadAutomationExamples('subtitle_health_auto_fix'),
  auto_sync_after_download: loadAutomationExamples('auto_sync_after_download'),
}

export function useDangerConfirm(settingKey: DangerSettingKey): {
  confirmThen: (apply: () => void) => void
  dialog: ReactNode
} {
  const { t } = useTranslation('common')
  const [pending, setPending] = useState<(() => void) | null>(null)
  const confirmThen = useCallback((apply: () => void) => setPending(() => apply), [])
  const loader = LOADERS[settingKey]
  const loadExamples = useMemo(() => (loader ? () => loader(t) : undefined), [loader, t])

  const dialog = (
    <DangerConfirmDialog
      open={pending !== null}
      title={t(`danger.settings.${settingKey}.title`)}
      what={t(`danger.settings.${settingKey}.what`)}
      loadExamples={loadExamples}
      confirmLabel={t('danger.enable')}
      onConfirm={() => {
        rememberAck(settingKey)
        pending?.()
        setPending(null)
      }}
      onCancel={() => setPending(null)}
    />
  )
  return { confirmThen, dialog }
}
