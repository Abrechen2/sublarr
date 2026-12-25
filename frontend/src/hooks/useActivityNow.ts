import { useQuery } from '@tanstack/react-query'
import { api } from '@/api/core'

/** Who a file belongs to: the show (or movie) and, for an episode, its "S01E15" label. */
export interface Subject {
  series_title: string
  season_episode: string
  kind: 'episode' | 'movie'
  year: number | null
}

/** A row of the subtitle automation queue that has not run yet. */
export interface WaitingAutomationItem extends Subject {
  id: number
  task_type: 'embedded_extract' | 'sidecar_translate' | 'auto_sync' | 'foreign_track_cleanup' | string
  title: string
  file_name: string
  target_language: string
  source_language: string | null
  /** 'pending', or 'failed' with a retry scheduled. */
  state: string
  attempt_count: number
  next_retry_at: string | null
  created_at: string | null
  /** The reason the last attempt failed, as the job wrote it. */
  error: string | null
}

export interface WaitingTranslation extends Subject {
  id: string
  title: string
  file_name: string
  created_at: string | null
}

export interface WaitingBatch {
  id: string
  remaining: number
  total: number
}

export interface WaitingTasks {
  partial?: boolean
  automation: { total: number; items: WaitingAutomationItem[] }
  translations: { total: number; items: WaitingTranslation[] }
  batches: WaitingBatch[]
}

export interface RecentJob extends Subject {
  id: string
  status: 'completed' | 'failed' | 'cancelled' | string
  title: string
  file_name: string
  error: string | null
  created_at: string | null
  completed_at: string | null
}

const WAITING_REFETCH_MS = 10000
const RECENT_REFETCH_MS = 15000
export const WAITING_LIST_LIMIT = 10

export function useWaitingTasks() {
  return useQuery({
    queryKey: ['waiting-tasks'],
    queryFn: async () => {
      const { data } = await api.get<WaitingTasks>('/system/waiting', { params: { limit: WAITING_LIST_LIMIT } })
      if (!Array.isArray(data?.batches) || ![data.automation, data.translations].every(queue =>
        Number.isInteger(queue?.total) && queue.total >= 0 && Array.isArray(queue.items)
      )) throw new Error('Invalid waiting task response')
      return data
    },
    refetchInterval: WAITING_REFETCH_MS,
  })
}

export function useRecentJobs(limit = 20) {
  return useQuery({
    queryKey: ['recent-jobs', limit],
    queryFn: async () => {
      const { data } = await api.get<{ jobs: RecentJob[] }>('/jobs/recent', { params: { limit } })
      if (!Array.isArray(data?.jobs) || !data.jobs.every(job => typeof job?.id === 'string')) {
        throw new Error('Invalid recent jobs response')
      }
      return data
    },
    refetchInterval: RECENT_REFETCH_MS,
  })
}
