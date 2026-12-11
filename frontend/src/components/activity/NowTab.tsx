import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useRunningTasks, type RunningTask } from '@/hooks/useRunningTasks'
import {
  useRecentJobs,
  useWaitingTasks,
  type RecentJob,
  type WaitingAutomationItem,
} from '@/hooks/useActivityNow'
import { useCancelJob } from '@/hooks/useApi'
import { ProgressBar } from '@/components/shared/ProgressBar'
import { toast } from '@/components/shared/Toast'
import { relativeTime } from '@/pages/Settings/scheduler/format'

type TFn = (k: string, o?: Record<string, unknown>) => string

const cardClass = 'rounded-lg p-4 bg-surface border border-border'

// Runs whose done/total is a count of parallel jobs, not progress through one run.
const COUNT_ONLY_TASKS = new Set(['translation', 'whisper'])

function SectionHeading({ children }: { children: React.ReactNode }) {
  return (
    // Not an <h2>: the global h2 style would override the small caps size.
    <div role="heading" aria-level={2} className="text-xs font-semibold uppercase tracking-wide text-[var(--text-muted)]">
      {children}
    </div>
  )
}

function Pill({ tone, children }: { tone: 'accent' | 'muted' | 'success' | 'error'; children: React.ReactNode }) {
  const colors = {
    accent: { background: 'var(--accent-bg)', color: 'var(--accent)' },
    muted: { background: 'var(--bg-elevated)', color: 'var(--text-muted)' },
    success: { background: 'var(--success-bg)', color: 'var(--success)' },
    error: { background: 'var(--error-bg)', color: 'var(--error)' },
  }[tone]
  return (
    <span className="shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium" style={colors}>
      {children}
    </span>
  )
}

function RunningCard({ task }: { task: RunningTask }) {
  const { t } = useTranslation('activity')
  const { t: tc } = useTranslation('common')
  const { t: ts } = useTranslation('settings')
  const name = tc(`running_tasks.task.${task.id}`, { defaultValue: task.id })
  const countOnly = COUNT_ONLY_TASKS.has(task.id)
  const showProgress = Boolean(task.total) && !countOnly
  const details = [
    countOnly && task.total ? t('now.count', { count: task.total }) : null,
    showProgress ? t('now.progress', { done: task.done ?? 0, total: task.total }) : null,
    task.started_at ? t('now.started', { when: relativeTime(task.started_at, ts as TFn) }) : null,
    task.dry_run ? tc('running_tasks.dry_run') : null,
  ].filter(Boolean)

  return (
    <div data-testid={`now-running-${task.id}`} className={cardClass}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium text-[var(--text-primary)]">{name}</div>
          {details.length > 0 && (
            <div className="mt-0.5 text-xs text-[var(--text-muted)]">{details.join(' · ')}</div>
          )}
        </div>
        {task.trigger && (
          <Pill tone={task.trigger === 'auto' ? 'accent' : 'muted'}>
            {t(`now.trigger.${task.trigger}`)}
          </Pill>
        )}
      </div>
      {showProgress ? (
        <ProgressBar value={task.done ?? 0} max={task.total ?? 0} className="mt-3" />
      ) : (
        <div className="mt-3 h-1.5 rounded-full overflow-hidden bg-[var(--border)]">
          <div className="h-full w-1/3 rounded-full animate-pulse bg-[var(--accent)]" />
        </div>
      )}
    </div>
  )
}

function automationLine(item: WaitingAutomationItem, t: TFn): string {
  const label = t(`now.task_type.${item.task_type}`, {
    lang: item.target_language,
    defaultValue: item.task_type,
  })
  const subject = item.title ? `${item.title} · ${item.file_name}` : item.file_name
  return `${subject} · ${label}`
}

function WaitingSection() {
  const { t } = useTranslation('activity')
  const { t: tc } = useTranslation('common')
  const { t: ts } = useTranslation('settings')
  const { data } = useWaitingTasks()
  const cancelJob = useCancelJob()
  const queryClient = useQueryClient()

  const automation = data?.automation ?? { total: 0, items: [] }
  const translations = data?.translations ?? { total: 0, items: [] }
  const batches = data?.batches ?? []
  // Batches are shown below but not counted: they already run, as one card above.
  const total = automation.total + translations.total

  const handleCancel = (jobId: string) => {
    cancelJob.mutate(jobId, {
      onSuccess: () => {
        toast(t('translations.cancel_success'), 'success')
        queryClient.invalidateQueries({ queryKey: ['waiting-tasks'] })
      },
      onError: () => toast(t('translations.cancel_failed'), 'error'),
    })
  }

  return (
    <section className="space-y-2" data-testid="now-waiting">
      <SectionHeading>{t('now.waiting', { count: total })}</SectionHeading>
      {total === 0 && batches.length === 0 ? (
        <p className="text-sm text-[var(--text-muted)]">{t('now.nothing_waiting')}</p>
      ) : (
        <div className="space-y-2">
          {automation.total > 0 && (
            <div className={cardClass}>
              <div className="mb-1.5 text-xs text-[var(--text-muted)]">{t('now.automation_queue')}</div>
              <ul className="space-y-1 text-sm text-[var(--text-primary)]">
                {automation.items.map((item) => (
                  <li key={item.id} className="truncate" title={item.file_name}>
                    {automationLine(item, t as TFn)}
                    {item.state === 'failed' && item.next_retry_at && (
                      <span className="text-xs text-[var(--text-muted)]">
                        {' · '}
                        {t('now.retry_at', { when: relativeTime(item.next_retry_at, ts as TFn) })}
                      </span>
                    )}
                  </li>
                ))}
              </ul>
              {automation.total > automation.items.length && (
                <div className="mt-1.5 text-xs text-[var(--text-muted)]">
                  {t('now.and_more', { count: automation.total - automation.items.length })}
                </div>
              )}
            </div>
          )}
          {translations.total > 0 && (
            <div className={cardClass}>
              <div className="mb-1.5 text-xs text-[var(--text-muted)]">{t('now.translation_queue')}</div>
              <ul className="space-y-1 text-sm text-[var(--text-primary)]">
                {translations.items.map((job) => (
                  <li key={job.id} className="flex items-center gap-2">
                    <span className="min-w-0 flex-1 truncate" title={job.file_name}>
                      {job.title ? `${job.title} · ${job.file_name}` : job.file_name}
                    </span>
                    <button
                      type="button"
                      aria-label={t('translations.cancel_job')}
                      title={t('translations.cancel_job')}
                      onClick={() => handleCancel(job.id)}
                      disabled={cancelJob.isPending}
                      className="shrink-0 p-1 rounded-md text-muted hover:text-error hover:bg-surface-hover transition-colors disabled:opacity-50"
                    >
                      <X size={14} />
                    </button>
                  </li>
                ))}
              </ul>
              {translations.total > translations.items.length && (
                <div className="mt-1.5 text-xs text-[var(--text-muted)]">
                  {t('now.and_more', { count: translations.total - translations.items.length })}
                </div>
              )}
            </div>
          )}
          {batches.map((batch) => (
            <div key={batch.id} className={`${cardClass} text-sm text-[var(--text-primary)]`}>
              {tc(`running_tasks.task.${batch.id}`, { defaultValue: batch.id })}
              {' · '}
              <span className="text-[var(--text-muted)]">
                {t('now.batch_left', { remaining: batch.remaining, total: batch.total })}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  )
}

function RecentRow({ job }: { job: RecentJob }) {
  const { t } = useTranslation('activity')
  const { t: ts } = useTranslation('settings')
  const tone = job.status === 'completed' ? 'success' : job.status === 'failed' ? 'error' : 'muted'
  const subject = job.title ? `${job.title} · ${job.file_name}` : job.file_name
  const when = job.completed_at ?? job.created_at
  return (
    <div data-testid={`now-recent-${job.id}`} className={`${cardClass} py-2.5`}>
      <div className="flex items-center gap-3">
        <Pill tone={tone}>{t(`now.status.${job.status}`, { defaultValue: job.status })}</Pill>
        <div className="min-w-0 flex-1 truncate text-sm text-[var(--text-primary)]" title={job.error ?? job.file_name}>
          {t('now.translation_of', { subject })}
          {job.error && <span className="text-[var(--text-muted)]">{` · ${job.error}`}</span>}
        </div>
        {when && (
          <span className="shrink-0 text-xs text-[var(--text-muted)]">{relativeTime(when, ts as TFn)}</span>
        )}
      </div>
    </div>
  )
}

/** Activity "Now": what runs, what waits, and what just finished. */
export function NowTab() {
  const { t } = useTranslation('activity')
  const { data: running } = useRunningTasks()
  const { data: recent } = useRecentJobs()
  const tasks = running?.tasks ?? []
  const jobs = recent?.jobs ?? []

  return (
    <div className="space-y-6" data-testid="now-tab">
      <section className="space-y-2" data-testid="now-running">
        <SectionHeading>{t('now.running')}</SectionHeading>
        {tasks.length === 0 ? (
          <p className="text-sm text-[var(--text-muted)]">{t('now.nothing_running')}</p>
        ) : (
          tasks.map((task) => <RunningCard key={task.id} task={task} />)
        )}
      </section>

      <WaitingSection />

      <section className="space-y-2" data-testid="now-recent">
        <SectionHeading>{t('now.recent')}</SectionHeading>
        {jobs.length === 0 ? (
          <p className="text-sm text-[var(--text-muted)]">{t('now.nothing_recent')}</p>
        ) : (
          jobs.map((job) => <RecentRow key={job.id} job={job} />)
        )}
      </section>
    </div>
  )
}
