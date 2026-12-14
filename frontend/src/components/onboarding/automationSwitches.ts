/** The overview entries that are one setting each, so the wizard can switch them
 *  right there. One-off runs and everything that needs its own service stay text. */
import type { DangerSettingKey } from '@/components/common/useDangerConfirm'

export interface AutomationSwitch {
  key: string
  /** Set when switching it on deletes or rewrites data and needs the warning. */
  danger?: DangerSettingKey
  /** Name of the single switch, for entries that have more than one. */
  label?: string
}

const risky = (key: DangerSettingKey, label?: string): AutomationSwitch => ({ key, danger: key, label })

export const AUTOMATION_SWITCHES: Partial<Record<string, AutomationSwitch[]>> = {
  extract: [{ key: 'subtitle_automation_enabled' }],
  sync: [risky('auto_sync_after_download')],
  dubtitle: [{ key: 'dubtitle_detection' }],
  foreign_tracks: [risky('foreign_track_sweep_enabled')],
  sign_cues: [risky('sign_cue_auto_clean')],
  processing: [
    risky('auto_process_hi_removal', 'hi_removal'),
    risky('auto_process_credit_removal', 'credit_removal'),
    risky('auto_process_common_fixes', 'common_fixes'),
  ],
  repair: [risky('auto_repair_enabled')],
}

export const AUTOMATION_SWITCH_KEYS = Object.values(AUTOMATION_SWITCHES).flatMap((list) =>
  (list ?? []).map((s) => s.key),
)

/** Entries with an off / ask / auto choice instead of a switch: item -> setting key. */
export const AUTOMATION_MODES: Partial<Record<string, string>> = {
  duplicates: 'duplicate_dialogue_mode',
}

export const AUTOMATION_MODE_KEYS = Object.values(AUTOMATION_MODES) as string[]
