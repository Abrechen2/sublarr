import type { ActionStatRow, ActionStats } from '@/api/system/statistics'

/** Action-log groups that count as repair (restores a file) and cleanup (removes or moves). */
export const REPAIR_GROUP = 'repair'
export const CLEANUP_GROUP = 'cleanup'

export interface RepairCleanupTotals {
  /** Successful actions of the repair group. One action is one log row, not one file. */
  repaired: number
  /** Successful actions of the cleanup group. */
  cleaned: number
  /** Failed actions of both groups. */
  failed: number
  /** The rows behind the numbers, most frequent first (legacy rows left out). */
  rows: ActionStatRow[]
}

/** The one definition the statistics page and the health page share. */
export function summarizeRepairCleanup(data: ActionStats | undefined): RepairCleanupTotals {
  const rows = (data?.by_action ?? [])
    .filter((r) => !r.legacy && (r.group === REPAIR_GROUP || r.group === CLEANUP_GROUP))
    .sort((a, b) => b.count - a.count)
  const done = (group: string) =>
    rows.filter((r) => r.group === group).reduce((sum, r) => sum + r.count - r.failed, 0)
  return {
    repaired: done(REPAIR_GROUP),
    cleaned: done(CLEANUP_GROUP),
    failed: rows.reduce((sum, r) => sum + r.failed, 0),
    rows,
  }
}
