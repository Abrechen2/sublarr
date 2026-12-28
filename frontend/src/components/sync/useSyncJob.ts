import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { getSyncJobStatus } from '@/api/client'
import { toast } from '@/components/shared/Toast'

type Start = () => Promise<{ job_id: string }>
const running = new Set<string>()
const reasons = new Set(['reference', 'offset', 'length', 'unavailable', 'rejected', 'failed', 'stale'])

/** A 202 is only a receipt. A lost job cannot safely be retried as a new write. */
export async function awaitSync(
  jobId: string,
  report?: (result: Record<string, unknown>) => void,
): Promise<string | null> {
  if (!jobId) return 'unknown'
  const deadline = Date.now() + (report ? 24 * 60 : 30) * 60_000
  let failures = 0
  while (Date.now() < deadline) {
    try {
      const job = await getSyncJobStatus(jobId)
      failures = 0
      if (job.result) report?.(job.result)
      if (job.status === 'completed' && !job.error) return null
      if (job.status === 'failed' || job.status === 'rejected' || job.error) {
        return job.error && reasons.has(job.error) ? job.error : 'failed'
      }
      if (!['running', 'queued'].includes(job.status)) return 'unknown'
    } catch (error) {
      const status = (error as { response?: { status?: number } })?.response?.status
      if (status === 404 || ++failures >= 3) return 'unknown'
    }
    await new Promise(resolve => setTimeout(resolve, report ? 5000 : 1500))
  }
  return 'unknown'
}

/** Finish tracking even when the dialog closes. Never submit twice for the same file. */
export function useSyncJob() {
  const { t } = useTranslation('library')
  return useCallback(async (path: string, start: Start) => {
    if (running.has(path)) {
      const busy = t('sync_job.busy')
      toast(busy, 'info')
      return busy
    }
    running.add(path)
    try {
      const { job_id } = await start()
      const reason = await awaitSync(job_id)
      if (!reason) {
        toast(t('series_detail.video_sync_done'), 'success')
        return null
      }
      const message = t(`sync_job.${reason}`)
      toast(message, 'error')
      return message
    } catch {
      const message = t('sync_job.unknown')
      toast(message, 'error')
      return message
    } finally {
      running.delete(path)
    }
  }, [t])
}
