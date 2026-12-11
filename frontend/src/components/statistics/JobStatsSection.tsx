/**
 * Scheduler runs per job in the range: how often each ran, failed or was
 * skipped, how long it took, what the newest run reported ("12 found"), the
 * sum of what the runs reported and how many actions they recorded.
 */
import { useTranslation } from 'react-i18next'
import type { JobStatRow } from '@/api/client'
import { categoryOf } from '@/lib/actionCategories'
import { jobNameKey } from '@/pages/Settings/scheduler/jobMeta'
import { CategoryPill } from '@/components/shared/CategoryPill'
import { fmtMs } from '@/components/statistics/format'

function fmt(n: number): string {
  return n.toLocaleString()
}

interface Props {
  jobs: JobStatRow[] | undefined
  /** Job id → actions its runs recorded (from /statistics/activity). */
  actionsByJob: Record<string, number>
}

export function JobStatsSection({ jobs, actionsByJob }: Props) {
  const { t } = useTranslation('statistics')
  const { t: ts } = useTranslation('settings')
  const { t: tc } = useTranslation('common')

  const jobName = (id: string) =>
    ts(jobNameKey(id), { defaultValue: tc(`running_tasks.task.${id}`, { defaultValue: id }) })
  const resultText = (result: Record<string, number> | null | undefined) => {
    const entries = Object.entries(result ?? {})
    if (entries.length === 0) return '–'
    return entries
      .map(([key, count]) =>
        t(`jobs.result.${key}`, { count, defaultValue: `${key}: ${count.toLocaleString()}` }),
      )
      .join(' · ')
  }

  if (!jobs || jobs.length === 0) {
    return <p className="text-xs text-muted">{t('jobs.empty')}</p>
  }

  return (
    <div className="space-y-1">
      <div className="rounded-lg bg-surface border border-border overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-muted uppercase text-[10px] border-b border-border">
              <th className="text-left px-3 py-2">{t('jobs.job')}</th>
              <th className="text-right px-3 py-2">{t('jobs.runs')}</th>
              <th className="text-right px-3 py-2">{t('jobs.failed')}</th>
              <th className="text-right px-3 py-2">{t('jobs.skipped')}</th>
              <th className="text-right px-3 py-2">{t('jobs.avg_duration')}</th>
              <th className="text-left px-3 py-2">{t('jobs.last_result')}</th>
              <th className="text-left px-3 py-2">{t('jobs.result_totals')}</th>
              <th className="text-right px-3 py-2">{t('jobs.actions')}</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((job) => (
              <tr key={job.job_id} className="border-b border-border" data-testid={`job-${job.job_id}`}>
                <td className="px-3 py-1.5">
                  <div className="flex items-center gap-2">
                    <CategoryPill category={categoryOf(job.job_id)} label={jobName(job.job_id)} />
                  </div>
                </td>
                <td className="px-3 py-1.5 text-right text-foreground tabular-nums">{fmt(job.runs)}</td>
                <td className={`px-3 py-1.5 text-right tabular-nums ${job.failed ? 'text-error' : 'text-secondary'}`}>
                  {job.failed ? fmt(job.failed) : '–'}
                </td>
                <td className="px-3 py-1.5 text-right text-secondary tabular-nums">
                  {job.skipped ? fmt(job.skipped) : '–'}
                </td>
                <td className="px-3 py-1.5 text-right text-secondary tabular-nums">{fmtMs(job.avg_duration_ms)}</td>
                <td className="px-3 py-1.5 text-secondary">{resultText(job.last_result)}</td>
                <td className="px-3 py-1.5 text-secondary">{resultText(job.result_totals)}</td>
                <td className="px-3 py-1.5 text-right text-secondary tabular-nums">
                  {actionsByJob[job.job_id] ? fmt(actionsByJob[job.job_id]) : '–'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-[11px] text-muted">{t('jobs.hint')}</p>
    </div>
  )
}
