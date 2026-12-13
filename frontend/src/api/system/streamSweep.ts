/** Stream sweep: every embedded text track as a sidecar, unwanted languages out of the container. */
import { api } from '@/api/core'

export type SweepAction = 'extract' | 'extract_remove' | 'remove' | 'keep' | 'skip'

export interface SweepScope {
  scope: 'all' | 'series' | 'video'
  series_id?: number
  instance?: string
  path?: string
}

export interface SweepTrack {
  stream_index: number | null
  sub_index: number
  language: string
  codec: string
  kind: string
  title: string
  action: SweepAction
  reason: string
  sidecar: string | null
}

export interface SweepVideo {
  video: string
  error: string
  remove_blocked: string
  tracks: SweepTrack[]
}

export interface SweepPreview {
  total_videos: number
  offset: number
  limit: number
  next_offset: number | null
  counts: Record<SweepAction, number>
  videos: SweepVideo[]
  allow_extract: boolean
  allow_remove: boolean
  /** Languages the default profile keeps; everything else is removed. */
  keep_languages: string[]
}

export interface SweepStatus {
  running: boolean
  dry_run: boolean
  total: number
  done: number
  extracted: number
  removed: number
  kept_unverified: number
  skipped: number
  failed: number
  /** Videos of the scope the next run still has to do (it resumes behind this one). */
  remaining: number
  /** Planned tracks by action over the videos done so far: the dry run's result. */
  planned: Record<SweepAction, number>
  /** The last videos; a dry run carries their per-track plan. */
  recent: { file: string; status: string; detail: string; tracks?: SweepTrack[] }[]
  last_file: string
  error: string
  allow_extract: boolean
  allow_remove: boolean
  /** Languages the default profile keeps; everything else is removed. */
  keep_languages: string[]
}

export async function previewSweep(scope: SweepScope, offset = 0): Promise<SweepPreview> {
  const { data } = await api.get('/repair/stream-sweep', { params: { ...scope, offset } })
  return data
}

export async function runSweep(
  scope: SweepScope,
  opts: { extract: boolean; remove: boolean; dry_run: boolean; limit?: number; resume?: boolean },
): Promise<{ total: number; remaining: number }> {
  const { data } = await api.post('/repair/stream-sweep/run', {
    ...scope,
    ...opts,
    // The panel asks through the danger dialog before a real run.
    acknowledge_risk: !opts.dry_run,
  })
  return data
}

export async function getSweepStatus(): Promise<SweepStatus> {
  const { data } = await api.get('/repair/stream-sweep/status')
  return data
}

export async function cancelSweep(): Promise<void> {
  await api.post('/repair/stream-sweep/cancel')
}
