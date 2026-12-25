import { useScannerStatus, useWantedBatchStatus, useWantedBatchProbeStatus } from '@/hooks/useWantedApi'
import { useSchedulerJobs } from '@/hooks/useSchedulerJobs'

export type AutomationState = 'active' | 'idle' | 'paused' | 'partial' | 'unknown'

/** Job ids that make up the wanted-subtitle automation pipeline. */
const AUTOMATION_JOB_IDS = ['wanted_scanner', 'wanted_search'] as const

/**
 * Single source of truth for the automation status shown in the dashboard
 * status stripe AND the footer status bar. Previously the two widgets derived
 * "paused"/"ready" from different endpoints and contradicted each other.
 *
 * - 'unknown' — the last scheduler or scanner request failed
 * - 'active'  — a scan/search/batch operation is running right now
 * - 'paused'  — every scheduler job of the pipeline is paused
 * - 'partial' — some (not all) pipeline jobs are paused
 * - 'idle'    — armed and waiting for the next scheduled run
 */
export function useAutomationState(refetchMs = 10000) {
  const { data: scannerStatus, isError: scanError } = useScannerStatus()
  const { data: scheduler, isError: schedulerError } = useSchedulerJobs(refetchMs)
  const { data: batchSearch } = useWantedBatchStatus(refetchMs)
  const { data: batchProbe } = useWantedBatchProbeStatus()

  const isRunning = Boolean(
    scannerStatus?.is_scanning ||
      scannerStatus?.is_searching ||
      batchSearch?.running ||
      batchProbe?.running
  )

  const jobs = scheduler?.jobs ?? []
  const automationJobs = jobs.filter((j) =>
    (AUTOMATION_JOB_IDS as readonly string[]).includes(j.id)
  )
  const pausedJobs = automationJobs.filter((j) => j.paused)

  let state: AutomationState = 'idle'
  if (scanError || schedulerError) state = 'unknown'
  else if (isRunning) state = 'active'
  else if (pausedJobs.length) {
    state = pausedJobs.length === automationJobs.length ? 'paused' : 'partial'
  }

  return {
    state,
    isRunning,
    pausedJobIds: pausedJobs.map((j) => j.id),
    scannerStatus,
    batchSearch,
    batchProbe,
  }
}
