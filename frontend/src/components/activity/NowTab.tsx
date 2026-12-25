import './now.css'
import { TaskStatus } from './TaskStatus'
import { useTranslation } from 'react-i18next'
import { useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useRunningTasks, type RunningTask } from '@/hooks/useRunningTasks'
import {
  useRecentJobs,
  useWaitingTasks,
  type RecentJob,
} from '@/hooks/useActivityNow'
import { useCancelJob } from '@/hooks/useApi'
import { ProgressBar } from '@/components/shared/ProgressBar'
import { toast } from '@/components/shared/Toast'
import { relativeTime } from '@/pages/Settings/scheduler/format'
import { CategoryPill } from '@/components/shared/CategoryPill'
import { categoryOf } from '@/lib/actionCategories'
import { EpisodeCell, ErrorInfo, LanguagePill, SeriesCell } from './SubjectCells'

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
          <div className="flex items-center gap-2">
            <CategoryPill category={categoryOf(task.id)} />
            <span className="text-sm font-medium text-[var(--text-primary)]">{name}</span>
          </div>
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
      {task.items?.map((item, index) => (
        <div key={index} className="mt-3 border-t border-border pt-2 text-sm [overflow-wrap:anywhere]">
          <div className="flex flex-wrap items-center gap-2">
            <SeriesCell subject={item} />
            {item.season_episode && <EpisodeCell subject={item} />}
            {item.stage && <Pill tone="muted">{item.stage === 'embedded' ? t('now.embedded') : item.stage}</Pill>}
            {item.provider && <Pill tone="accent">{t('now.downloading', { provider: item.provider })}</Pill>}
            {item.source && <LanguagePill code={item.source} />}
            {item.source && item.target && <span>→</span>}
            {item.target && <LanguagePill code={item.target} />}
          </div>
          <div className="text-xs text-[var(--text-secondary)]">
            {[item.backend, item.model, item.total ? t('now.lines', { done: item.done ?? 0, total: item.total }) : null].filter(Boolean).join(' · ')}
          </div>
          {!!item.total && <ProgressBar value={item.done ?? 0} max={item.total} className="mt-2" />}
        </div>
      ))}
      {showProgress ? (
        <ProgressBar value={task.done ?? 0} max={task.total ?? 0} className="mt-3" />
      ) : task.items?.some((item) => item.total) ? null : (
        <div className="mt-3 h-1.5 rounded-full overflow-hidden bg-[var(--border)]">
          <div className="h-full w-1/3 rounded-full animate-pulse bg-[var(--accent)]" />
        </div>
      )}
    </div>
  )
}

function WaitingSection() {
  const { t } = useTranslation('activity')
  const { t: tc } = useTranslation('common')
  const { t: ts } = useTranslation('settings')
  const { data, isPending, isError } = useWaitingTasks()
  const incomplete = isPending || isError || data?.partial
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
      <SectionHeading>{incomplete ? t('now.waiting_title') : t('now.waiting', { count: total })}</SectionHeading>
      <TaskStatus loading={isPending} error={isError} partial={data?.partial}
        empty={!total && !batches.length ? t('now.nothing_waiting') : undefined} />
      {(total > 0 || batches.length > 0) && (
        <div className="space-y-2">
          {automation.total > 0 && (
            <div className={`${cardClass} overflow-x-auto`}>
              <div className="mb-1.5 text-xs text-[var(--text-muted)]">{t('now.automation_queue')}</div>
              <table className="now-list w-full sm:min-w-[36rem] text-sm">
                <thead className="max-sm:sr-only">
                  <tr className="text-left text-xs text-[var(--text-muted)]">
                    <th className="py-1 pr-3 font-medium">{t('now.col_series')}</th>
                    <th className="py-1 pr-3 font-medium">{t('now.col_episode')}</th>
                    <th className="py-1 pr-3 font-medium">{t('now.col_task')}</th>
                    <th className="py-1 pr-3 font-medium">{t('now.col_lang')}</th>
                    <th className="py-1 font-medium">{t('now.col_info')}</th>
                  </tr>
                </thead>
                <tbody>
                  {automation.items.map((item) => (
                    <tr key={item.id} className="border-t border-[var(--border)] align-top" title={item.file_name}>
                      <td className="py-1.5 pr-3"><SeriesCell subject={item} /></td>
                      <td className="py-1.5 pr-3"><EpisodeCell subject={item} /></td>
                      <td className="py-1.5 pr-3">
                        <CategoryPill
                          category={categoryOf(item.task_type)}
                          label={t(`now.task_name.${item.task_type}`, { defaultValue: item.task_type })}
                        />
                      </td>
                      <td className="py-1.5 pr-3"><LanguagePill code={item.target_language} /></td>
                      <td className="task-info py-1.5 text-xs text-[var(--text-muted)]">
                        {item.state === 'failed' && item.next_retry_at
                          ? t('now.retry_at', { when: relativeTime(item.next_retry_at, ts as TFn) })
                          : null}
                        <ErrorInfo error={item.error} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {automation.total > automation.items.length && (
                <div className="mt-1.5 text-xs text-[var(--text-muted)]">
                  {t('now.and_more', { count: automation.total - automation.items.length })}
                </div>
              )}
            </div>
          )}
          {translations.total > 0 && (
            <div className={`${cardClass} overflow-x-auto`}>
              <div className="mb-1.5 text-xs text-[var(--text-muted)]">{t('now.translation_queue')}</div>
              <ul className="space-y-1 text-sm text-[var(--text-primary)]">
                {translations.items.map((job) => (
                  <li key={job.id} className="flex items-center gap-2">
                    <span className="flex min-w-0 flex-1 items-center gap-3" title={job.file_name}>
                      <SeriesCell subject={job} />
                      <EpisodeCell subject={job} />
                      <CategoryPill category="translation" />
                    </span>
                    <button
                      type="button"
                      aria-label={t('translations.cancel_job')}
                      title={t('translations.cancel_job')}
                      onClick={() => handleCancel(job.id)}
                      disabled={cancelJob.isPending || isError}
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

function RecentTable({ jobs }: { jobs: RecentJob[] }) {
  const { t } = useTranslation('activity')
  const { t: ts } = useTranslation('settings')
  return (
    <div className={`${cardClass} overflow-x-auto`}>
      <table className="now-list w-full sm:min-w-[36rem] text-sm">
        <thead className="max-sm:sr-only">
          <tr className="text-left text-xs text-[var(--text-muted)]">
            <th className="py-1 pr-3 font-medium">{t('now.col_status')}</th>
            <th className="py-1 pr-3 font-medium">{t('now.col_series')}</th>
            <th className="py-1 pr-3 font-medium">{t('now.col_episode')}</th>
            <th className="py-1 pr-3 font-medium">{t('now.col_task')}</th>
            <th className="py-1 pr-3 font-medium">{t('now.col_info')}</th>
            <th className="py-1 text-right font-medium">{t('now.col_when')}</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => {
            const tone = job.status === 'completed' ? 'success' : job.status === 'failed' ? 'error' : 'muted'
            const when = job.completed_at ?? job.created_at
            return (
              <tr key={job.id} data-testid={`now-recent-${job.id}`} className="border-t border-[var(--border)] align-top" title={job.file_name}>
                <td className="task-result py-1.5 pr-3"><Pill tone={tone}>{t(`now.status.${job.status}`, { defaultValue: job.status })}</Pill></td>
                <td className="py-1.5 pr-3"><SeriesCell subject={job} /></td>
                <td className="py-1.5 pr-3"><EpisodeCell subject={job} /></td>
                <td className="task-kind py-1.5 pr-3"><CategoryPill category="translation" /></td>
                <td className="task-info py-1.5 pr-3"><ErrorInfo error={job.error} /></td>
                <td className="task-time py-1.5 text-right text-xs text-[var(--text-muted)]">
                  {when ? relativeTime(when, ts as TFn) : null}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** Activity "Now": what runs, what waits, and what just finished. */
export function NowTab() {
  const { t } = useTranslation('activity')
  const { data: running, isPending: loadingRuns, isError: runsError } = useRunningTasks()
  const { data: recent, isPending: loadingRecent, isError: recentError } = useRecentJobs()
  const tasks = running?.tasks ?? []
  const jobs = recent?.jobs ?? []

  return (
    <div className="space-y-6" data-testid="now-tab">
      <section className="space-y-2" data-testid="now-running">
        <SectionHeading>{t('now.running')}</SectionHeading>
        <TaskStatus loading={loadingRuns} error={runsError} partial={running?.partial}
          empty={!tasks.length ? t('now.nothing_running') : undefined} />
        {tasks.map((task) => <RunningCard key={task.id} task={task} />)}
      </section>

      <WaitingSection />

      <section className="space-y-2" data-testid="now-recent">
        <SectionHeading>{t('now.recent')}</SectionHeading>
        <TaskStatus loading={loadingRecent} error={recentError}
          empty={!jobs.length ? t('now.nothing_recent') : undefined} />
        {jobs.length > 0 && <RecentTable jobs={jobs} />}
      </section>
    </div>
  )
}
