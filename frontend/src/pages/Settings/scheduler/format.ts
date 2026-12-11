// Wording for scheduler jobs, shared by the scheduler settings page and the
// Activity page's "Scheduled" tab. Keys live in the `settings` namespace.

import type { SchedulerJob } from '@/lib/types'

// Status dot colour: derived from the most recent run.
export function statusDotColor(status?: string | null): string {
  switch (status) {
    case 'ok':
      return 'var(--success)'
    // 'timeout_abandoned' belongs here rather than with the warnings: the run
    // never ended — the job was asked to stop and did not.
    case 'error':
    case 'timeout_abandoned':
      return 'var(--error)'
    // 'timeout_not_started' sits here because the job never ran: its own
    // health is unknown rather than bad, and the pool that starved it is the
    // thing to go and look at.
    case 'timeout':
    case 'missed':
    case 'timeout_not_started':
      return 'var(--warning)'
    case 'skipped_overlap':
      return 'var(--text-muted)'
    default:
      return 'var(--border)'
  }
}

export function triggerLabel(
  job: SchedulerJob,
  t: (k: string, o?: Record<string, unknown>) => string,
): string {
  const trig = job.trigger
  if (trig.type === 'interval') {
    const s = trig.seconds ?? 0
    if (s >= 3600) return t('scheduler.every_hours', { n: Math.round(s / 3600) })
    if (s >= 60) return t('scheduler.every_minutes', { n: Math.round(s / 60) })
    return t('scheduler.every_seconds', { n: s })
  }
  const hour = trig.hour ?? '*'
  // "4:0" reads like a typo; a plain number minute is shown as "4:00".
  const minute = /^\d$/.test(String(trig.minute ?? '')) ? `0${trig.minute}` : (trig.minute ?? '*')
  const dow = trig.day_of_week
  const zone = ` (${trig.timezone ?? 'UTC'})`
  if (dow) return t('scheduler.cron_weekly', { dow, hour, minute }) + zone
  return t('scheduler.cron_daily', { hour, minute }) + zone
}

export function relativeTime(
  iso: string | null,
  t: (k: string, o?: Record<string, unknown>) => string,
): string {
  if (!iso) return t('scheduler.never', { defaultValue: '—' })
  const diff = (Date.now() - new Date(iso).getTime()) / 1000
  // The sign matters: this same helper renders "Last run" (past) and "Next run"
  // (future). Taking the absolute value and formatting both with the past-tense
  // strings made every scheduled job read "2 h ago" — including one that had
  // just run and was due again in two minutes.
  const future = diff < 0
  const abs = Math.abs(diff)
  if (abs < 60) return t(future ? 'scheduler.due_now' : 'scheduler.just_now')
  if (abs < 3600)
    return t(future ? 'scheduler.in_minutes' : 'scheduler.minutes_ago', {
      n: Math.round(abs / 60),
    })
  return t(future ? 'scheduler.in_hours' : 'scheduler.hours_ago', {
    n: Math.round(abs / 3600),
  })
}

/** Due jobs first; paused jobs and jobs without a next run go last. */
export function sortByNextRun(jobs: SchedulerJob[]): SchedulerJob[] {
  const key = (job: SchedulerJob) =>
    job.paused || !job.next_run_time ? Number.POSITIVE_INFINITY : new Date(job.next_run_time).getTime()
  return [...jobs].sort((a, b) => key(a) - key(b) || a.id.localeCompare(b.id))
}
