/** Wanted / search types. */

/**
 * Probe gate state stored on a wanted row (null = not classified yet).
 * Mirrors backend db/probe_state.py.
 */
export type ProbeState = 'verified' | 'analyzing' | 'unanalyzable'
/** Filter / summary keys: the stored states plus the NULL bucket. */
export const PROBE_FILTER_STATES = ['verified', 'analyzing', 'unanalyzable', 'unclassified'] as const
export type ProbeFilterState = (typeof PROBE_FILTER_STATES)[number]

export interface WantedItem {
  id: number
  item_type: 'episode' | 'movie'
  sonarr_series_id: number | null
  sonarr_episode_id: number | null
  radarr_movie_id: number | null
  title: string
  season_episode: string
  file_path: string
  existing_sub: string
  embedded_languages: Array<{ lang: string; format: string }>
  missing_languages: string[]
  target_language: string
  status: 'wanted' | 'searching' | 'found' | 'failed' | 'ignored' | 'extracted' | 'provisional'
  last_search_at: string
  search_count: number
  error: string
  retry_after: string | null
  added_at: string
  updated_at: string
  upgrade_candidate: number
  current_score: number
  instance_name?: string
  subtitle_type: 'full' | 'forced'
  /** True when a search decision log is stored (GET /wanted/<id>/decision). */
  has_decision_log?: boolean
  /** Probe gate: was the file actually evaluated? null = not classified. */
  probe_state?: ProbeState | null
  /** Short reason code (probe_failed, unsupported_container, file_missing). */
  probe_reason?: string | null
}

export interface WantedGroup {
  /** Stable group identity — equals file_path. */
  key: string
  title: string
  season_episode: string
  file_path: string
  item_type: 'episode' | 'movie'
  instance_name?: string
  /** One WantedItem per target_language, sorted alphabetically (de < en). */
  languages: WantedItem[]
}

export interface PaginatedWanted {
  data: WantedItem[]
  page: number
  per_page: number
  total: number
  total_pages: number
}

export interface WantedSummary {
  total: number
  /** Items still without a subtitle: status "wanted", not an upgrade candidate (#61 A27). */
  missing: number
  by_type: Record<string, number>
  by_status: Record<string, number>
  by_existing: Record<string, number>
  by_subtitle_type: Record<string, number>
  upgradeable: number
  /**
   * Wanted items the search will never pick up again: at the attempt cap
   * without the slow-mode retry window (#199). Counted with the same
   * predicate the search filter uses, so the number describes the behaviour
   * rather than a nicer version of it.
   */
  exhausted: number
  /** Rows per probe gate state; "unclassified" counts the NULL rows. */
  by_probe_state?: Partial<Record<ProbeFilterState, number>>
  scan_running: boolean
  last_scan_at: string
}

export interface SearchResult {
  provider: string
  subtitle_id: string
  language: string
  format: string
  filename: string
  release_info: string
  score: number
  score_breakdown?: Record<string, number>
  hearing_impaired: boolean
  forced?: boolean
  /** full | forced | signs */
  kind?: string
  machine_translated?: boolean
  mt_confidence?: number
  uploader_trust_bonus?: number
  matches: string[]
}

export interface WantedSearchResponse {
  wanted_id: number
  target_results: SearchResult[]
  source_results: SearchResult[]
}

export interface WantedBatchStatus {
  running: boolean
  total: number
  processed: number
  found: number
  failed: number
  skipped: number
  current_item: string | null
}

// ─── Filter Presets & Batch Actions ──────────────────────────────────────────

export type FilterOperator = 'eq' | 'neq' | 'contains' | 'starts' | 'gt' | 'lt' | 'in'
export type FilterScope = 'wanted' | 'library' | 'history'

export interface FilterCondition {
  field: string
  op: FilterOperator
  value: string | string[] | number | boolean
}

export interface FilterGroup {
  logic: 'AND' | 'OR'
  conditions: (FilterCondition | FilterGroup)[]
}

export interface FilterPreset {
  id: number
  name: string
  scope: FilterScope
  conditions: FilterGroup
  is_default: boolean
  created_at: string
  updated_at: string
}

export interface SearchResultSeries {
  id: number
  title: string
}

export interface SearchResultEpisode {
  id: number
  series_id: number
  title: string
  season_episode: string
}

export interface SearchResultSubtitle {
  id: number
  file_path: string
  provider_name: string
  language: string
}

export interface GlobalSearchResults {
  query: string
  series: SearchResultSeries[]
  episodes: SearchResultEpisode[]
  subtitles: SearchResultSubtitle[]
}

export type BatchAction =
  | 'ignore'
  | 'unignore'
  | 'blacklist'
  | 'export'
  | 'extract'
  | 'translate'
  /**
   * Clears the search backoff so the scheduler picks the items up again. For
   * after an install-level fix: slow mode assumes the subtitle is unavailable,
   * and outlives its cause when what was actually broken was the install.
   */
  | 'reset_attempts'

export interface BatchActionResult {
  success: boolean
  action: BatchAction
  affected: number
  item_ids: number[]
  warning?: string
}
