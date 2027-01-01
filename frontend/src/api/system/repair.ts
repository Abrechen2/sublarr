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
  format_changed?: boolean
  /** The evidence has a gap; only a deliberate pick acts on it. */
  unverified?: boolean
  /** "file": nothing proves it is still the downloaded file. "numbering": the number may be absolute. */
  unverified_reason?: '' | 'file' | 'numbering'
  converted?: boolean
  sidecar_sha?: string | null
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

/** Send the findings back; ``sidecars`` picks among the findings the audit still reports. */
export async function requeueWrongEpisodes(
  language?: string,
  sidecars?: string[],
  sidecarSha?: Record<string, string>,
): Promise<void> {
  await api.post('/repair/wrong-episodes/requeue', {
    ...(language ? { language } : {}),
    ...(sidecars ? { sidecars } : {}),
    ...(sidecarSha ? { sidecar_sha: sidecarSha } : {}),
  })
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
  /** What the cheap witnesses said: other-language sidecar, runtime, header, embedded track. */
  evidence?: { kind: 'sibling' | 'runtime' | 'header' | 'embedded' | 'history' | 'owner_elsewhere'; verdict: 'fits' | 'foreign'; detail: string }[]
}

export interface DuplicateDialogueGroup {
  series: string
  language: string
  format: string
  dialogue_lines: number
  /** The releases do not say which member is wrong: the user picks. */
  undecided: boolean
  /** Too short to tell a copy from a section every episode repeats: no flag, no requeue. */
  ambiguous?: boolean
  /** The same spoken lines, or nearly the same (then `similarity` < 1). */
  match?: 'exact' | 'near'
  similarity?: number
  /** The members' videos are one file under several episodes: the subtitles are right. */
  duplicate_video?: boolean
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

/** Evidence codes of the language-agreement audit (backend `agreement_evidence`). */
export type AgreementEvidence =
  | 'embedded_disagrees'
  | 'embedded_own_language_disagrees'
  | 'embedded_offset'
  | 'sidecars_disagree'
  | 'sidecar_offset'
  | 'cues_past_video_end'
  | 'ends_early'
  | 'far_fewer_lines'
  | 'same_dialogue_as_other_episode'
  | 'synopsis_names_other_episode'

/** One sidecar the video's own evidence names. Side A is the culprit, side B what it was held against. */
export interface AgreementFinding {
  video: string
  kind: 'wrong_episode_or_content' | 'misaligned'
  /** The sidecar the evidence names (always `sidecar_a`). */
  culprit: string
  evidence: AgreementEvidence[]
  language_a: string
  language_b: string
  sidecar_a: string
  /** Empty when side B is an embedded track (`source_b` = embedded, `stream_b` its index). */
  sidecar_b: string
  source_b: 'sidecar' | 'embedded'
  stream_b: number | null
  share: number
  baseline: number
  lift: number
  /** Seconds the culprit is late against side B (`misaligned` only). */
  offset_s: number | null
  lines_a: number
  lines_b: number
  text_check: { status: string; similarity: number | null } | null
  /** The other episode's video that holds the same dialogue (twin evidence only). */
  twin_of: string
  /** The episode the sidecar reads like per its synopsis, with both scores (synopsis evidence only). */
  synopsis: { season: number; episode: number; own: number; other: number } | null
  duration_s: number | null
  /** The culprit file as the scan saw it (null when it could not be read). */
  culprit_mtime_ns: string | null
  culprit_size: number | null
  culprit_sha256?: string | null
}

/** The last finished result of the language-agreement audit, plus the running pass. */
export interface LanguageAgreementScan {
  count: number
  findings: AgreementFinding[]
  /** Disagreements nothing could attribute to one file: counted, never listed. */
  unclear: number
  /** Videos whose embedded tracks a later pass still has to read. */
  pending: number
  videos: number
  cancelled?: boolean
  scanned: boolean
  finished_at: string | null
  params: { language?: string | null; text_check?: boolean; max_extracts?: number | null }
  job: AuditJob
}

/** Last result and progress. Never scans: `runLanguageAgreement` does, in the background. */
export async function getLanguageAgreement(): Promise<LanguageAgreementScan> {
  const { data } = await api.get('/repair/language-agreement')
  return data
}

export async function runLanguageAgreement(language?: string): Promise<void> {
  await api.post('/repair/language-agreement/run', language ? { language } : {})
}

export async function cancelLanguageAgreement(): Promise<void> {
  await api.post('/repair/language-agreement/cancel')
}

/** Trash the picked culprit sidecars (restorable) and search their languages again. */
export interface AgreementRequeueItem {
  video: string
  language: string
  /** The finding's `culprit`: requeue only when it is still exactly this file. */
  path?: string
  mtime_ns?: string | number | null
  size?: number | null
  sha256?: string
}

export async function requeueLanguageAgreement(
  items: AgreementRequeueItem[],
): Promise<{ requeued: number }> {
  const { data } = await api.post('/repair/language-agreement/requeue', { items })
  return data
}

/** One sign cue in a sidecar's dialogue (backend `srt_sign_cues`). `strong` has two signals; `under` is the speech shown at the same time. */
export interface SignCue {
  position: number
  start_ms: number
  end_ms: number
  text: string
  confidence: 'strong' | 'possible'
  /** The signals, joined by `+`: repeated, spans_speech, label, slow; `over_speech` alone. */
  reason: string
  under: string
  /** The fansub's own ASS typesets this cue as a sign. */
  confirmed: boolean
}

export interface SignCueFinding {
  video: string
  sidecar: string
  language: string
  cues: number
  strong: number
  confirmed: number
  possible: number
  sha256: string
  signs: SignCue[]
}

/** The last finished sign-cue scan, plus the running pass. */
export interface SignCueScan {
  count: number
  strong: number
  possible: number
  files: number
  videos: number
  truncated?: boolean
  cancelled?: boolean
  /** Set when the automatic mode ran after the scan: counts per outcome plus `cues`. */
  auto_cleaned?: Record<string, number>
  findings: SignCueFinding[]
  scanned: boolean
  finished_at: string | null
  job: AuditJob
}

export async function getSignCues(): Promise<SignCueScan> {
  const { data } = await api.get('/repair/sign-cues')
  return data
}

export async function runSignCues(language?: string): Promise<void> {
  await api.post('/repair/sign-cues/run', language ? { language } : {})
}

export async function cancelSignCues(): Promise<void> {
  await api.post('/repair/sign-cues/cancel')
}

export interface SignCueCleanItem {
  path: string
  /** The cues to remove; nothing is chosen for the caller. */
  positions: number[]
  /** The SHA-256 of the file the scan read; a changed file is skipped. */
  sha256: string
}

/** Remove the picked cues; the original stays as a backup. Counts per outcome. */
export async function cleanSignCues(items: SignCueCleanItem[]): Promise<Record<string, number>> {
  const { data } = await api.post('/repair/sign-cues/clean', {
    items,
    // The panel asks for confirmation before it calls this.
    acknowledge_risk: true,
  })
  return data.result
}
