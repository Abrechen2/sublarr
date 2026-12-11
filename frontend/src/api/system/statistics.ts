/** Grouped analytics API (V1.6 #9) — /api/v1/statistics/<group>. */
import { api } from '../core'

export type StatRange = '24h' | '7d' | '30d' | 'all'

export interface SubtitlesStats {
  range: string
  total: number
  by_source: Record<string, number>
  by_provider: Record<string, number>
  by_language: Record<string, number>
  avg_score: number
  sync_runs: number
  sync_ok: number
  /** Runs that tried and did not sync (older servers: absent). */
  sync_failed?: number
  /** Runs that had nothing to do; neither success nor failure. */
  sync_skipped?: number
  /** ok / (runs - skipped). */
  sync_rate: number | null
}

export interface TranslationStats {
  range: string
  /** Translation backend calls (one per batch of lines), not translated files. */
  total: number
  succeeded?: number
  by_backend: Record<string, number>
  total_chars: number
  total_cost_micro_usd: number
  avg_latency_ms: number
  pass_rate: number
  mt_awaiting_original: number
}

export interface ProviderStatRow {
  provider: string
  searches: number
  hit_rate: number
  downloads: number
  failures: number
  avg_score: number
  avg_response_ms: number
  auto_disabled: boolean
}

export interface SystemStats {
  cpu_percent: number
  memory_percent: number
  disk_percent: number
  uptime_seconds: number
  db_size_bytes: number
  scheduler_runs: {
    job_id: string
    status: string
    duration_ms: number
    result?: Record<string, number> | null
  }[]
}

export interface LibraryStats {
  subtitle_files: number
  languages: string[]
  /** Every wanted_items row (found, ignored and provisional ones included). */
  wanted_items: number
  /** Rows still searched for (status "wanted"). */
  wanted_open?: number
}

export interface TrendsStats {
  range: string
  dates: string[]
  downloads: number[]
  translations: number[]
  syncs: number[]
}

export async function getSubtitlesStats(range: StatRange): Promise<SubtitlesStats> {
  const { data } = await api.get('/statistics/subtitles', { params: { range } })
  return data
}

export async function getTranslationStats(range: StatRange): Promise<TranslationStats> {
  const { data } = await api.get('/statistics/translation', { params: { range } })
  return data
}

export async function getProvidersStats(): Promise<{ providers: ProviderStatRow[] }> {
  const { data } = await api.get('/statistics/providers')
  return data
}

export async function getSystemStats(): Promise<SystemStats> {
  const { data } = await api.get('/statistics/system')
  return data
}

export async function getLibraryStats(): Promise<LibraryStats> {
  const { data } = await api.get('/statistics/library')
  return data
}

export async function getTrendsStats(range: StatRange): Promise<TrendsStats> {
  const { data } = await api.get('/statistics/trends', { params: { range } })
  return data
}

/** One action of the action log in the range (docs/ACTION_LOG.md). */
export interface ActionStatRow {
  action: string
  group: string
  /** A row from before the action column: `action` is its old event type. */
  legacy: boolean
  count: number
  failed: number
  /** schedule / automation / webhook / manual / unknown → count */
  triggers: Record<string, number>
}

/** What Sublarr did in the range — /statistics/activity. */
export interface ActionStats {
  range: string
  total: number
  failed: number
  by_group: Record<string, number>
  by_action: ActionStatRow[]
  by_trigger: Record<string, number>
  /** Scheduler job id → actions its runs recorded. */
  by_job: Record<string, number>
  daily: { dates: string[]; groups: Record<string, number[]> }
}

/** Scheduler runs of one job in the range — /statistics/jobs. */
export interface JobStatRow {
  job_id: string
  runs: number
  ok: number
  failed: number
  skipped: number
  avg_duration_ms: number
  last_started_at: string | null
  last_status: string | null
  /** Counts the newest successful run reported ({found: 12}). */
  last_result: Record<string, number> | null
  /** Additive counts summed over the successful runs. */
  result_totals: Record<string, number>
}

export async function getActionStats(range: StatRange): Promise<ActionStats> {
  const { data } = await api.get('/statistics/activity', { params: { range } })
  return data
}

export async function getJobStats(range: StatRange): Promise<{ range: string; jobs: JobStatRow[] }> {
  const { data } = await api.get('/statistics/jobs', { params: { range } })
  return data
}

export type ForeignTrackSweepPhase = 'idle' | 'enumerate' | 'probe' | 'strip'

/** What the foreign-track sweep has cleaned — /statistics/foreign-tracks. */
export interface ForeignTrackStats {
  files_stripped: number
  tracks_removed: number
  bytes_freed_total: number
  bytes_freed_30d: number
  scan_counts: Record<'pending' | 'clean' | 'affected' | 'stripped' | 'failed', number>
  phase: ForeignTrackSweepPhase
  paused_reason: string | null
  /** Stable code for paused_reason (translated in the UI), null when unknown. */
  paused_code?: string | null
}

export async function getForeignTrackStats(): Promise<ForeignTrackStats> {
  const { data } = await api.get('/statistics/foreign-tracks')
  return data
}
