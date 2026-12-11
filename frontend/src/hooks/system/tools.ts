import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from '@/components/shared/Toast'
import {
  getFfprobeStats, triggerFfprobeCleanup, triggerDbVacuum,
  getActionLog, getActionLogFacets,
} from '@/api/client'
import { getUndoPreflight, type ActionLogQuery } from '@/api/system/activity'

// ─── ffprobe Cache ────────────────────────────────────────────────────────────

export function useFfprobeStats() {
  return useQuery({ queryKey: ['ffprobe-stats'], queryFn: getFfprobeStats })
}

export function useFfprobeCleanup() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: triggerFfprobeCleanup,
    onSuccess: (r) => {
      toast(`Removed ${r.removed} stale ffprobe cache entries`)
      void qc.invalidateQueries({ queryKey: ['ffprobe-stats'] })
    },
    onError: () => toast('Cleanup failed', 'error'),
  })
}

// ─── Database Vacuum ─────────────────────────────────────────────────────────

export function useDbVacuum() {
  return useMutation({
    mutationFn: triggerDbVacuum,
    onSuccess: (r) => toast(r.message ?? 'Database vacuumed'),
    onError: () => toast('Vacuum failed', 'error'),
  })
}

// ─── Action log (History) ─────────────────────────────────────────────────────

export function useActionLog(query: ActionLogQuery) {
  return useQuery({
    queryKey: ['activity', 'actions', query],
    queryFn: () => getActionLog(query),
    staleTime: 15_000,
  })
}

export function useActionLogFacets() {
  return useQuery({
    queryKey: ['activity', 'facets'],
    queryFn: getActionLogFacets,
    staleTime: 60_000,
  })
}

/** Whether an entry can be undone now (and how long a video restore takes). */
export function useUndoPreflight(id: number, enabled: boolean) {
  return useQuery({
    queryKey: ['activity', 'undo-preflight', id],
    queryFn: () => getUndoPreflight(id),
    enabled,
    staleTime: 0,
  })
}
