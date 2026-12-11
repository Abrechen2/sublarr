import { useTranslation } from 'react-i18next'
import { useSchedulerJobs } from '@/hooks/useSchedulerJobs'
import { useSchedulerMutations } from '@/hooks/useSchedulerMutations'
import { toast } from '@/components/shared/Toast'
import { jobDescKey, jobNameKey } from '@/pages/Settings/scheduler/jobMeta'
import { InfoTooltip } from '@/components/shared/InfoTooltip'
import { CategoryPill } from '@/components/shared/CategoryPill'
import { categoryOf } from '@/lib/actionCategories'
import {
  relativeTime,
  sortByNextRun,
  statusDotColor,
  triggerLabel,
} from '@/pages/Settings/scheduler/format'
import type { SchedulerJob } from '@/lib/types'

type TFn = (k: string, o?: Record<string, unknown>) => string

// Longest error text shown in the table; the full text is the cell's tooltip.
const ERROR_PREVIEW_CHARS = 60

function LastRun({ job }: { job: SchedulerJob }) {
  const { t } = useTranslation('settings')
  const run = job.last_run
  if (!run) return <span className="text-[var(--text-muted)]">–</span>
  const error = run.error_msg ?? ''
  const shortError = error.length > ERROR_PREVIEW_CHARS ? `${error.slice(0, ERROR_PREVIEW_CHARS)}…` : error
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-0.5" title={error || undefined}>
      <span className="inline-flex items-center gap-1.5">
        <span className="block h-2 w-2 rounded-full" style={{ backgroundColor: statusDotColor(run.status) }} />
        <span className="text-[var(--text-primary)]">
          {t(`scheduler.status.${run.status}`, { defaultValue: run.status })}
        </span>
      </span>
      <span className="text-[var(--text-muted)]">
        {relativeTime(run.finished_at ?? run.started_at, t as TFn)}
        {shortError && ` · ${shortError}`}
      </span>
    </span>
  )
}

function ScheduledRow({ job }: { job: SchedulerJob }) {
  const { t } = useTranslation('activity')
  const { t: ts } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const mut = useSchedulerMutations(job.id)
  // Settings names first, then the status-bar names, then the raw id.
  const jobName = (id: string) =>
    ts(jobNameKey(id), { defaultValue: tc(`running_tasks.task.${id}`, { defaultValue: id }) })
  const busy = mut.pause.isPending || mut.resume.isPending

  const togglePause = () => {
    const action = job.paused ? mut.resume : mut.pause
    action.mutate(undefined, {
      onSuccess: () => toast(ts(job.paused ? 'scheduler.toast.resumed' : 'scheduler.toast.paused')),
      onError: (e: unknown) => toast(e instanceof Error ? e.message : t('scheduled.action_failed'), 'error'),
    })
  }

  return (
    <tr data-testid={`scheduled-row-${job.id}`} className="border-t border-[var(--border)] align-top">
      <td className="py-2.5 pr-4">
        <div className="flex items-center gap-2">
          <CategoryPill category={categoryOf(job.id)} />
          <span className="text-[var(--text-primary)]">{jobName(job.id)}</span>
          <InfoTooltip text={ts(jobDescKey(job.id), { defaultValue: jobName(job.id) })} />
        </div>
      </td>
      <td className="py-2.5 pr-4">
        {job.paused ? (
          <>
            <span className="rounded-full px-2 py-0.5 text-[11px] font-medium bg-[var(--warning-bg)] text-[var(--warning)]">
              {ts('scheduler.paused')}
            </span>
            <div className="mt-0.5 text-xs text-[var(--text-muted)]">{t('scheduled.paused_note')}</div>
          </>
        ) : (
          <span className="font-medium text-[var(--text-primary)]">
            {relativeTime(job.next_run_time, ts as TFn)}
          </span>
        )}
        <div className="text-xs text-[var(--text-muted)]">
          {t(job.paused ? 'scheduled.interval_paused' : 'scheduled.interval', {
            every: triggerLabel(job, ts as TFn),
          })}
        </div>
      </td>
      <td className="py-2.5 pr-4 text-xs">
        <LastRun job={job} />
      </td>
      <td className="py-2.5 text-right">
        <button
          type="button"
          onClick={togglePause}
          disabled={busy}
          className="rounded-md px-2.5 py-1 text-xs text-[var(--text-secondary)] hover:bg-[var(--bg-elevated)] hover:text-[var(--text-primary)] disabled:opacity-50"
        >
          {ts(job.paused ? 'scheduler.resume' : 'scheduler.pause')}
        </button>
      </td>
    </tr>
  )
}

/** Activity "Scheduled": every scheduler job by its next run. */
export function ScheduledTab() {
  const { t } = useTranslation('activity')
  const { data, isLoading, isError } = useSchedulerJobs()

  if (isLoading) return <p className="text-sm text-[var(--text-muted)]">{t('scheduled.loading')}</p>
  if (isError) return <p className="text-sm text-[var(--error)]">{t('scheduled.error')}</p>

  const jobs = sortByNextRun(data?.jobs ?? [])
  if (jobs.length === 0) return <p className="text-sm text-[var(--text-muted)]">{t('scheduled.empty')}</p>

  return (
    <div className="rounded-lg bg-surface border border-border px-4 py-2 overflow-x-auto" data-testid="scheduled-tab">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-xs text-[var(--text-muted)]">
            <th className="py-2 pr-4 font-medium">{t('scheduled.col_task')}</th>
            <th className="py-2 pr-4 font-medium">{t('scheduled.col_next')}</th>
            <th className="py-2 pr-4 font-medium">{t('scheduled.col_last')}</th>
            <th className="py-2" aria-label={t('scheduled.col_actions')} />
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <ScheduledRow key={job.id} job={job} />
          ))}
        </tbody>
      </table>
    </div>
  )
}
