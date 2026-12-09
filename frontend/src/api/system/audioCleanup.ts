/** Audio-track cleanup: audio tracks of languages that are not on the keep list out of the container. */
import { api } from '@/api/core'
import type { SweepScope } from '@/api/system/streamSweep'

export type AudioScope = SweepScope
export type AudioAction = 'keep' | 'remove'

export interface AudioTrack {
  stream_index: number
  language: string
  raw_language: string
  codec: string
  channels: number
  title: string
  action: AudioAction
  reason: string
}

export interface AudioVideo {
  video: string
  error: string
  blocked: string
  tracks: AudioTrack[]
}

export interface AudioPreview {
  total_videos: number
  offset: number
  limit: number
  next_offset: number | null
  counts: Record<AudioAction, number>
  videos: AudioVideo[]
  allow_remove: boolean
  keep_languages: string[]
}

export interface AudioStatus {
  running: boolean
  dry_run: boolean
  total: number
  done: number
  /** Videos of the scope the next run still has to do (it resumes behind this one). */
  remaining: number
  /** Planned tracks by action over the videos done so far: the dry run's result. */
  planned: Record<AudioAction, number>
  removed: number
  skipped: number
  failed: number
  /** The last videos; a dry run carries their per-track plan. */
  recent: { file: string; status: string; detail: string; tracks?: AudioTrack[] }[]
  last_file: string
  error: string
  allow_remove: boolean
  keep_languages: string[]
}

export async function previewAudioCleanup(scope: AudioScope, offset = 0): Promise<AudioPreview> {
  const { data } = await api.get('/repair/audio-cleanup', { params: { ...scope, offset } })
  return data
}

export async function runAudioCleanup(
  scope: AudioScope,
  opts: { dry_run: boolean; limit?: number; resume?: boolean },
): Promise<{ total: number; remaining: number }> {
  const { data } = await api.post('/repair/audio-cleanup/run', {
    ...scope,
    ...opts,
    // The panel asks through the danger dialog before a real run.
    acknowledge_risk: !opts.dry_run,
  })
  return data
}

export async function getAudioCleanupStatus(): Promise<AudioStatus> {
  const { data } = await api.get('/repair/audio-cleanup/status')
  return data
}

export async function cancelAudioCleanup(): Promise<void> {
  await api.post('/repair/audio-cleanup/cancel')
}
