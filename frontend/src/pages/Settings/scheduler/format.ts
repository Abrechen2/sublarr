// Wording for scheduler jobs, shared by the scheduler settings page and the
// Activity page's "Scheduled" tab. Keys live in the `settings` namespace.

import type { SchedulerJob } from '@/lib/types'
import { browserTimeZone } from '@/components/cleanup/sweepSchedule'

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

const PLAIN_NUMBER = /^\d{1,2}$/

/** Offset of `zone` from UTC in minutes at `at` (DST included). */
function zoneOffsetMinutes(zone: string, at: Date): number {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: zone,
    hourCycle: 'h23',
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: 'numeric',
    minute: 'numeric',
  }).formatToParts(at)
  const n = (type: string) => Number(parts.find((p) => p.type === type)?.value)
  return Math.round((Date.UTC(n('year'), n('month') - 1, n('day'), n('hour'), n('minute')) - at.getTime()) / 60000)
}

/**
 * A wall-clock time of a cron trigger, read in the zone the server fires it in
 * (UTC unless the trigger names one), shown in `toZone` — the zone the user
 * lives in. Null when it cannot be converted (zone unknown to the browser).
 * `dayShift` is how many days the conversion moved the time (matters for weekly triggers).
 */
export function convertCronTime(
  hour: number,
  minute: number,
  fromZone: string,
  toZone: string,
  now: Date = new Date(),
): { hour: number; minute: number; dayShift: number } | null {
  try {
    const guess = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), hour, minute)
    // Two passes settle the offset around a DST change.
    let instant = guess - zoneOffsetMinutes(fromZone, new Date(guess)) * 60000
    instant = guess - zoneOffsetMinutes(fromZone, new Date(instant)) * 60000
    const local = new Date(instant + zoneOffsetMinutes(toZone, new Date(instant)) * 60000)
    const dayShift = Math.round((Date.UTC(local.getUTCFullYear(), local.getUTCMonth(), local.getUTCDate()) - Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate())) / 86400000)
    return { hour: local.getUTCHours(), minute: local.getUTCMinutes(), dayShift }
  } catch {
    return null
  }
}

/** Plain hour list ("3" or "3,15") + plain minute shown in `localZone`; null when not that simple. */
function localCronTimes(trig: { hour?: string | number; minute?: string | number; timezone?: string | null; day_of_week?: string | null }, localZone: string) {
  const hours = String(trig.hour ?? '').split(',')
  const minute = String(trig.minute ?? '')
  if (!hours.every((h) => PLAIN_NUMBER.test(h)) || !PLAIN_NUMBER.test(minute)) return null
  const converted = hours.map((h) => convertCronTime(Number(h), Number(minute), trig.timezone ?? 'UTC', localZone))
  if (converted.some((c) => c === null)) return null
  const times = converted as { hour: number; minute: number; dayShift: number }[]
  // A weekly trigger whose weekday moves, or minutes that differ, cannot be shown with the one-line wording.
  if (trig.day_of_week && times.some((c) => c.dayShift !== 0)) return null
  if (new Set(times.map((c) => c.minute)).size !== 1) return null
  return { hour: times.map((c) => c.hour).join(','), minute: String(times[0].minute) }
}

export function triggerLabel(
  job: SchedulerJob,
  t: (k: string, o?: Record<string, unknown>) => string,
  localZone: string = browserTimeZone(),
): string {
  const trig = job.trigger
  if (trig.type === 'interval') {
    const s = trig.seconds ?? 0
    if (s >= 3600) return t('scheduler.every_hours', { n: Math.round(s / 3600) })
    if (s >= 60) return t('scheduler.every_minutes', { n: Math.round(s / 60) })
    return t('scheduler.every_seconds', { n: s })
  }
  // The server fires a cron trigger in its own zone (UTC unless it names one);
  // the user reads it in theirs, so a plain time is converted and shown without a zone tag.
  const local = localCronTimes(trig, localZone)
  const hour = local?.hour ?? trig.hour ?? '*'
  const rawMinute = local?.minute ?? trig.minute ?? '*'
  // "4:0" reads like a typo; a plain number minute is shown as "4:00".
  const minute = /^\d$/.test(String(rawMinute)) ? `0${rawMinute}` : rawMinute
  const dow = trig.day_of_week
  const zone = local ? '' : ` (${trig.timezone ?? 'UTC'})`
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
