import { describe, it, expect } from 'vitest'
import { triggerLabel } from '../format'
import type { SchedulerJob } from '@/lib/types'

const t = (k: string, o?: Record<string, unknown>) => `${k}|${o?.hour}:${o?.minute}`

describe('triggerLabel', () => {
  it('pads a single-digit cron minute ("4:00", not "4:0")', () => {
    const job = { trigger: { type: 'cron', hour: '4', minute: '0', timezone: 'UTC' } } as unknown as SchedulerJob

    expect(triggerLabel(job, t, 'UTC')).toBe('scheduler.cron_daily|4:00')
  })

  it('keeps a two-digit or wildcard minute as it is', () => {
    const job = { trigger: { type: 'cron', hour: '3', minute: '15', timezone: 'UTC' } } as unknown as SchedulerJob
    const any = { trigger: { type: 'cron', hour: '*', minute: '*/5', timezone: 'UTC' } } as unknown as SchedulerJob

    expect(triggerLabel(job, t, 'UTC')).toBe('scheduler.cron_daily|3:15')
    expect(triggerLabel(any, t, 'UTC')).toBe('scheduler.cron_daily|*:*/5 (UTC)')
  })

  it('shows a UTC trigger in the user\'s own zone (3:50 UTC is 4:50 in Berlin in winter)', () => {
    const job = { trigger: { type: 'cron', hour: '3', minute: '50' } } as unknown as SchedulerJob

    expect(triggerLabel(job, t, 'Europe/Berlin')).toBe('scheduler.cron_daily|4:50')
  })

  it('converts every hour of a list and keeps a trigger zone other than UTC in mind', () => {
    const list = { trigger: { type: 'cron', hour: '3,15', minute: '50', timezone: 'UTC' } } as unknown as SchedulerJob
    const berlin = { trigger: { type: 'cron', hour: '4', minute: '0', timezone: 'Europe/Berlin' } } as unknown as SchedulerJob

    expect(triggerLabel(list, t, 'Europe/Berlin')).toBe('scheduler.cron_daily|4,16:50')
    expect(triggerLabel(berlin, t, 'Europe/Berlin')).toBe('scheduler.cron_daily|4:00')
  })

  it('keeps the zone tag when the time cannot be converted (ranges, weekday shifts)', () => {
    const range = { trigger: { type: 'cron', hour: '1-6', minute: '0', timezone: 'UTC' } } as unknown as SchedulerJob
    const weekly = { trigger: { type: 'cron', hour: '23', minute: '30', day_of_week: 'sun', timezone: 'UTC' } } as unknown as SchedulerJob

    expect(triggerLabel(range, t, 'Europe/Berlin')).toBe('scheduler.cron_daily|1-6:00 (UTC)')
    expect(triggerLabel(weekly, t, 'Europe/Berlin')).toBe('scheduler.cron_weekly|23:30 (UTC)')
  })
})
