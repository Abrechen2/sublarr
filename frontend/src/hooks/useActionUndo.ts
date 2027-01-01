/**
 * Undo of an action-log entry (POST /activity/<id>/undo, docs/ACTION_LOG.md).
 *
 * Nothing is shown as undone before the server says so: a direct revert
 * answers with the entry, a video restore runs in the background and is
 * polled until it ended. Every outcome is a toast, and the list is reloaded
 * so the row shows the server's state.
 */
import { useCallback, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import { toast } from '@/components/shared/Toast'
import { getUndoJob, undoAction, type ActionLogEntry } from '@/api/system/activity'
import { headline } from '@/components/activity/actionLogFormat'
import { invalidateSubtitleFiles } from './subtitleFileQueries'

const POLL_MS = 2000

interface ServerRefusal { code?: string | null; error?: string | null; message?: string | null }

function refusalOf(err: unknown): ServerRefusal {
  const data = (err as { response?: { data?: unknown } })?.response?.data
  return data && typeof data === 'object' ? (data as ServerRefusal) : { code: 'network' }
}

function reason(t: TFunction, refusal: ServerRefusal): string {
  const fallback = refusal.error ?? refusal.message ?? t('history.log.undo.error.restore_failed')
  return refusal.code
    ? t(`history.log.undo.error.${refusal.code}`, { defaultValue: fallback })
    : fallback
}

/** "Hell's Paradise · S01E03", or the whole headline for an entry without a subject. */
function subjectOf(entry: ActionLogEntry, t: TFunction): string {
  return [entry.subject_title, entry.episode_label].filter(Boolean).join(' · ') || headline(entry, t)
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

export function useActionUndo() {
  const { t } = useTranslation('activity')
  const qc = useQueryClient()
  const [pending, setPending] = useState<ReadonlySet<number>>(new Set())

  const setRunning = useCallback((id: number, running: boolean) => {
    setPending((prev) => {
      const next = new Set(prev)
      if (running) next.add(id)
      else next.delete(id)
      return next
    })
  }, [])

  const failed = useCallback(
    (refusal: ServerRefusal) =>
      toast(t('history.log.undo.toast.failed', { reason: reason(t, refusal) }), 'error'),
    [t],
  )

  const follow = useCallback(async (handle: string, entry: ActionLogEntry) => {
    for (;;) {
      await sleep(POLL_MS)
      let job
      try {
        job = await getUndoJob(handle)
      } catch (err) {
        failed(refusalOf(err))
        return
      }
      if (job.status === 'done') {
        toast(t('history.log.undo.toast.done', { title: subjectOf(job.entry ?? entry, t) }), 'success')
        return
      }
      if (job.status === 'failed') {
        failed(job)
        return
      }
    }
  }, [t, failed])

  const undo = useCallback(async (entry: ActionLogEntry) => {
    setRunning(entry.id, true)
    try {
      const result = await undoAction(entry.id)
      if (result.status === 'running') {
        toast(t('history.log.undo.toast.running', { count: result.estimate_minutes ?? 1 }), 'info')
        await follow(result.handle, entry)
      } else {
        toast(t('history.log.undo.toast.done', { title: subjectOf(result.entry ?? entry, t) }), 'success')
      }
    } catch (err) {
      failed(refusalOf(err))
    } finally {
      setRunning(entry.id, false)
      // An undo brings files back from the trash, moves or replaces them.
      invalidateSubtitleFiles(qc)
    }
  }, [t, qc, follow, failed, setRunning])

  return { undo, pending }
}
