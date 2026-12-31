import { api } from '../core'

// ─── Action log (docs/ACTION_LOG.md) ─────────────────────────────────────────

export type ActionGroup =
  | 'download' | 'translation' | 'extraction' | 'cleanup' | 'delete'
  | 'scan' | 'sync' | 'repair' | 'other'

export type ActionTrigger = 'schedule' | 'manual' | 'webhook' | 'automation'

export type UndoKind = 'trash_batch' | 'sub_bak' | 'remux_bak' | 'health_fix' | 'db' | 'sidecar_move'

export interface ActionUndo {
  kind: UndoKind
  ref: string | null
  expires_at: string | null
  undone_at: string | null
  expired: boolean
  available: boolean
}

export interface ActionLogEntry {
  id: number
  event_type: string
  action: string
  group: ActionGroup
  status: string
  trigger: ActionTrigger | null
  job_id: string | null
  job_run_id: number | null
  file_path: string | null
  subject_title: string | null
  episode_label: string | null
  series_id: number | null
  movie_id: number | null
  episode_id: number | null
  standalone_series_id: number | null
  standalone_movie_id: number | null
  instance_name: string | null
  language: string | null
  summary_key: string
  params: Record<string, unknown> | null
  details: Record<string, unknown> | null
  undo: ActionUndo | null
  created_at: string
}

export interface PaginatedActionLog {
  data: ActionLogEntry[]
  page: number
  per_page: number
  total: number
  total_pages: number
}

export interface ActionLogQuery {
  page?: number
  perPage?: number
  groups?: ActionGroup[]
  seriesId?: number
  instanceName?: string
  triggers?: ActionTrigger[]
  q?: string
  since?: string
  until?: string
}

export interface ActionLogFacets {
  all_groups: ActionGroup[]
  groups: { group: ActionGroup; count: number }[]
  actions: { action: string; group: ActionGroup; count: number }[]
  triggers: { trigger: ActionTrigger; count: number }[]
  series: { series_id: number; instance_name: string | null; title: string | null; count: number }[]
}

export async function getActionLog(query: ActionLogQuery): Promise<PaginatedActionLog> {
  const params: Record<string, unknown> = { page: query.page ?? 1, per_page: query.perPage ?? 50 }
  if (query.groups?.length) params.group = query.groups.join(',')
  if (query.seriesId !== undefined) params.series_id = query.seriesId
  if (query.instanceName !== undefined) params.instance_name = query.instanceName
  if (query.triggers?.length) params.trigger = query.triggers.join(',')
  if (query.q) params.q = query.q
  if (query.since) params.since = query.since
  if (query.until) params.until = query.until
  const { data } = await api.get('/activity', { params })
  return data
}

export async function getActionLogFacets(): Promise<ActionLogFacets> {
  const { data } = await api.get('/activity/facets')
  return data
}

// ─── Undo (POST /activity/<id>/undo) ─────────────────────────────────────────

export type UndoErrorCode =
  | 'not_found' | 'not_undoable' | 'already_undone' | 'undo_in_progress' | 'expired'
  | 'backup_missing' | 'changed_since' | 'target_occupied' | 'target_missing'
  | 'invalid_ref' | 'busy' | 'restore_failed'

export type UndoResult =
  | { status: 'undone'; entry: ActionLogEntry; undone_entry_id: number | null }
  | { status: 'running'; handle: string; estimate_minutes: number; entry: ActionLogEntry }

export interface UndoPreflight {
  available: boolean
  code?: UndoErrorCode
  message?: string
  background?: boolean
  estimate_minutes?: number
}

export interface UndoJob {
  status: 'running' | 'done' | 'failed'
  estimate_minutes?: number
  code?: UndoErrorCode | null
  message?: string | null
  entry?: ActionLogEntry | null
}

export async function undoAction(id: number): Promise<UndoResult> {
  const { data } = await api.post(`/activity/${id}/undo`)
  return data
}

export async function getUndoPreflight(id: number): Promise<UndoPreflight> {
  const { data } = await api.get(`/activity/${id}/undo`)
  return data
}

export async function getUndoJob(handle: string): Promise<UndoJob> {
  const { data } = await api.get(`/activity/undo/jobs/${handle}`)
  return data
}
