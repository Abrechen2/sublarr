/** Repair of subtitles damaged by the pre-1.6.6 processing pipeline. */
import { api } from '@/api/core'

export interface RepairScan {
  damaged: number
  untouched: number
  missing_from_disk: number
  unresolvable: number
  /** Quarantined as another episode's subtitle — replaced, never repaired. */
  quarantined: number
  already_repaired: number
  /** Repaired as far as provable; edited lines still carry "�". */
  partially_repaired: number
  partially_repaired_files: string[]
  recoverable_from_backup: number
  needs_download: number
  needs_download_by_provider: Record<string, number>
}

export interface RepairStatus {
  running: boolean
  dry_run: boolean
  language: string | null
  total: number
  done: number
  repaired: number
  partial: number
  from_bak: number
  from_provider: number
  skipped_unprovable: number
  skipped_nothing_to_restore: number
  failed: number
  /** Needed a download this pass did not make (backups only, or quota spent). */
  deferred: number
  local_only: boolean
  quota_exhausted: boolean
  resume_at: string | null
  last_file: string
  error: string
  recent: { file: string; status: string }[]
}

export async function scanDamaged(language?: string): Promise<RepairScan> {
  const { data } = await api.get('/repair/scan', { params: language ? { language } : {} })
  return data
}

export async function startRepair(opts: {
  language?: string
  dry_run?: boolean
  local_only?: boolean
  limit?: number
}): Promise<void> {
  await api.post('/repair/run', opts)
}

export async function getRepairStatus(): Promise<RepairStatus> {
  const { data } = await api.get('/repair/status')
  return data
}

/** A saved subtitle whose winning release names another episode than its video. */
export interface WrongEpisodeFinding {
  video: string
  sidecar: string
  language: string
  provider: string
  subtitle_id: string
  release: string
  reason: string
}

export async function scanWrongEpisodes(
  language?: string,
): Promise<{ count: number; findings: WrongEpisodeFinding[] }> {
  const { data } = await api.get('/repair/wrong-episodes', {
    params: language ? { language } : {},
  })
  return data
}

export async function requeueWrongEpisodes(language?: string): Promise<void> {
  await api.post('/repair/wrong-episodes/requeue', language ? { language } : {})
}

/** One sidecar of a group of episodes that hold the same dialogue. */
export interface DuplicateDialogueMember {
  video: string
  sidecar: string
  /** S01E02, from the video's name; empty when it names no episode. */
  episode: string
  modified_at: number
  size_bytes: number
  /** Whether the winning release names this member's own episode. */
  provenance: 'match' | 'mismatch' | 'unknown'
  release: string
  /** The audit suggests trashing this one. */
  flagged: boolean
  /** How well the lines fit the video's own embedded track; null without one. */
  embedded_lift?: number | null
  /** The embedded track says this member belongs to its video (a hint only). */
  likely_owner?: boolean
}

export interface DuplicateDialogueGroup {
  series: string
  language: string
  format: string
  dialogue_lines: number
  /** The releases do not say which member is wrong: the user picks. */
  undecided: boolean
  /** The same spoken lines, or nearly the same (then `similarity` < 1). */
  match?: 'exact' | 'near'
  similarity?: number
  members: DuplicateDialogueMember[]
}

/** Progress of an audit that runs in the background. */
export interface AuditJob {
  running: boolean
  done: number
  total: number
  files_read: number
  cancel_requested: boolean
  started_at: string | null
  finished_at: string | null
  error: string
}

/** The last finished result of the audit, plus the running pass. */
export interface DuplicateDialogueScan {
  count: number
  groups: DuplicateDialogueGroup[]
  files_read: number
  capped: boolean
  /** The last pass was stopped early: the groups are those found until then. */
  cancelled: boolean
  /** False until one pass has finished. */
  scanned: boolean
  finished_at: string | null
  params: { language?: string | null; instance?: string | null }
  job: AuditJob
}

/** Last result and progress. Never scans: `runDuplicateDialogue` does, in the background. */
export async function getDuplicateDialogue(): Promise<DuplicateDialogueScan> {
  const { data } = await api.get('/repair/duplicate-dialogue')
  return data
}

export async function runDuplicateDialogue(language?: string): Promise<void> {
  await api.post('/repair/duplicate-dialogue/run', language ? { language } : {})
}

export async function cancelDuplicateDialogue(): Promise<void> {
  await api.post('/repair/duplicate-dialogue/cancel')
}

/** Trash the picked sidecars (restorable) and search their languages again. */
export async function requeueDuplicateDialogue(paths: string[]): Promise<{ requeued: number }> {
  const { data } = await api.post('/repair/duplicate-dialogue/requeue', { paths })
  return data
}
