/** "What happens next" as translation keys, in the order Sublarr does it:
 *  scan, extract, search, what happens to a download, translation, upkeep. */

export interface NextStep {
  key: string
  params?: Record<string, unknown>
}

export function nextSteps(
  values: Record<string, string>,
  translationBackend: string | null,
): NextStep[] {
  const on = (key: string) => values[key] === 'true'
  const step = (key: string, when: boolean, params?: Record<string, unknown>): NextStep[] =>
    when ? [{ key: `summary.${key}`, params }] : []
  const searchOn = on('automation_enabled')

  return [
    ...step('next_scan', true),
    ...step('next_extract', on('subtitle_automation_enabled')),
    ...step('next_search', searchOn, { count: Number(values.search_interval_hours) }),
    ...step('next_manual', !searchOn),
    ...step('next_repair', on('auto_repair_enabled')),
    ...step('next_sync', on('auto_sync_after_download')),
    ...step('next_hi_removal', on('auto_process_hi_removal')),
    ...step('next_credit_removal', on('auto_process_credit_removal')),
    ...step('next_common_fixes', on('auto_process_common_fixes')),
    ...step('next_translation', translationBackend !== null, { backend: translationBackend }),
    ...step('next_sign_cues', on('sign_cue_auto_clean')),
    ...step('next_upgrade', on('upgrade_enabled')),
    ...step('next_dubtitle', on('dubtitle_detection')),
    ...step('next_foreign_tracks', on('foreign_track_sweep_enabled')),
    ...step('next_settings', true),
  ]
}
