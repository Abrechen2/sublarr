/** The kinds of things Sublarr does, each with one colour used wherever an action is named. */

export const ACTION_CATEGORIES = [
  'download',
  'translation',
  'extraction',
  'cleanup',
  'delete',
  'repair',
  'sync',
  'scan',
  'other',
] as const

export type ActionCategory = (typeof ACTION_CATEGORIES)[number]

/** Queue task types, scheduler job ids and background-run ids. */
const CATEGORY_BY_ID: Record<string, ActionCategory> = {
  // queue task types
  sidecar_translate: 'translation',
  embedded_extract: 'extraction',
  auto_sync: 'sync',
  foreign_track_cleanup: 'cleanup',
  // background runs and scheduler jobs
  translation: 'translation',
  batch_translate: 'translation',
  whisper: 'translation',
  mt_approval: 'translation',
  mt_reseek: 'translation',
  wanted_search: 'download',
  upgrade_scan: 'download',
  batch_search: 'download',
  wanted_revive: 'download',
  stream_sweep: 'extraction',
  batch_extract: 'extraction',
  series_extract: 'extraction',
  subtitle_automation: 'extraction',
  audio_cleanup: 'cleanup',
  foreign_track_sweep: 'cleanup',
  cleanup: 'cleanup',
  dedup_scan: 'cleanup',
  orphan_scan: 'cleanup',
  subtitle_repair: 'repair',
  repair_resume: 'repair',
  subtitle_health_sweep: 'repair',
  wanted_scanner: 'scan',
  standalone_scan: 'scan',
  batch_probe: 'scan',
  dubtitle_scan: 'scan',
  duplicate_dialogue: 'scan',
  language_agreement: 'scan',
  sign_cues: 'scan',
}

export function categoryOf(id: string): ActionCategory {
  return CATEGORY_BY_ID[id] ?? 'other'
}
