import i18n from '@/i18n'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from '@/components/shared/Toast'
import {
  getFfprobeStats, triggerFfprobeCleanup, triggerDbVacuum,
  getActionLog, getActionLogFacets,
} from '@/api/client'
import { getUndoPreflight, type ActionLogQuery } from '@/api/system/activity'
import { useTranslation } from 'react-i18next'

// ─── ffprobe Cache ────────────────────────────────────────────────────────────

export function useFfprobeStats() {
  return useQuery({ queryKey: ['ffprobe-stats'], queryFn: getFfprobeStats })
}

export function useFfprobeCleanup() {
  const { t: tText } = useTranslation('common')
  const qc = useQueryClient()
  return useMutation({
    mutationFn: triggerFfprobeCleanup,
    onSuccess: (r) => {
      toast(i18n.t('common:texts.tools.removedCache', { count: r.removed }))
      void qc.invalidateQueries({ queryKey: ['ffprobe-stats'] })
    },
    onError: () => toast(tText('texts.tools.cleanupFailed'), 'error'),
  })
}

// ─── Database Vacuum ─────────────────────────────────────────────────────────

export function useDbVacuum() {
  const { t: tText } = useTranslation('common')
  return useMutation({
    mutationFn: triggerDbVacuum,
    onSuccess: (r) => toast(r.message ?? tText('texts.tools.databaseVacuumed')),
    onError: () => toast(tText('texts.tools.vacuumFailed'), 'error'),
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
