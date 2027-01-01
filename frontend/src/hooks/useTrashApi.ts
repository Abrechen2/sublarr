import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getTrashOverview,
  restoreSidecarBatch,
  deleteSidecarBatch,
  deleteMkvBackup,
  restoreMkvBackup,
} from '@/api/trash'
import { toast } from '@/components/shared/Toast'
import i18n from '@/i18n'
import { invalidateSubtitleFiles } from './subtitleFileQueries'

const TRASH_KEY = ['trash']

export function useTrashOverview() {
  return useQuery({
    queryKey: TRASH_KEY,
    queryFn: getTrashOverview,
    staleTime: 30_000,
  })
}

export function useRestoreSidecarBatch() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (batchId: string) => restoreSidecarBatch(batchId),
    onSuccess: (result) => {
      if (result.failed > 0) {
        toast(
          i18n.t(result.restored > 0 ? 'common:trash.toast.restored_partly' : 'common:trash.toast.restored_none', {
            restored: result.restored,
            failed: result.failed,
          }),
          'error',
        )
      } else {
        toast(i18n.t('common:trash.toast.restored', { count: result.restored }))
      }
      invalidateSubtitleFiles(qc)
    },
    onError: () => toast(i18n.t('common:trash.toast.restore_failed'), 'error'),
  })
}

export function useDeleteSidecarBatch() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (batchId: string) => deleteSidecarBatch(batchId),
    onSuccess: () => {
      toast(i18n.t('common:trash.toast.batch_deleted'))
      qc.invalidateQueries({ queryKey: TRASH_KEY })
      qc.invalidateQueries({ queryKey: ['activity'] })
    },
    onError: () => toast(i18n.t('common:trash.toast.delete_failed'), 'error'),
  })
}

export function useDeleteMkvBackup() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (backupPath: string) => deleteMkvBackup(backupPath),
    onSuccess: () => {
      toast(i18n.t('common:trash.toast.backup_deleted'))
      qc.invalidateQueries({ queryKey: TRASH_KEY })
      qc.invalidateQueries({ queryKey: ['activity'] })
    },
    onError: () => toast(i18n.t('common:trash.toast.delete_failed'), 'error'),
  })
}

export function useRestoreMkvBackup() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      backupPath,
      videoPath,
      deleteSidecars,
    }: {
      backupPath: string
      videoPath: string
      deleteSidecars: boolean
    }) => restoreMkvBackup(backupPath, videoPath, deleteSidecars),
    onSuccess: (result) => {
      const msg =
        result.sidecars_deleted > 0
          ? i18n.t('common:trash.toast.video_restored_with_sidecars', { count: result.sidecars_deleted })
          : i18n.t('common:trash.toast.video_restored')
      toast(msg)
      invalidateSubtitleFiles(qc)
    },
    onError: () => toast(i18n.t('common:trash.toast.restore_failed'), 'error'),
  })
}
