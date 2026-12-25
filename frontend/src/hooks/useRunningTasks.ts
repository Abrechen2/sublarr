import { useQuery } from '@tanstack/react-query'
import { api } from '@/api/core'

import type { Subject } from './useActivityNow'

export interface RunningItem extends Subject {
  source?: string
  target?: string
  backend?: string
  model?: string
  provider?: string
  stage?: string
  done?: number
  total?: number
}

export interface RunningTask {
  items?: RunningItem[]
  id: string
  done: number | null
  /** null while the size of the run is not known. */
  total: number | null
  started_at: string | null
  dry_run: boolean
  /** Who started the run; null where the source does not record it. */
  trigger?: 'manual' | 'auto' | null
}

const BUSY_REFETCH_MS = 5000
const IDLE_REFETCH_MS = 10000

export function useRunningTasks() {
  return useQuery({
    queryKey: ['running-tasks'],
    queryFn: async () => {
      const { data } = await api.get<{ tasks: RunningTask[]; partial?: boolean }>('/system/running')
      // A reverse proxy may return an HTML login page with status 200.
      if (!Array.isArray(data?.tasks) || !data.tasks.every(task =>
        typeof task?.id === 'string' && (task.items == null || Array.isArray(task.items))
      )) throw new Error('Invalid running task response')
      return data
    },
    staleTime: 2000,
    refetchInterval: (query) =>
      query.state.data?.tasks.length ? BUSY_REFETCH_MS : IDLE_REFETCH_MS,
  })
}
