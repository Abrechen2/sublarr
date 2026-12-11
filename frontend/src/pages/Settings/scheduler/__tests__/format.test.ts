import { describe, it, expect } from 'vitest'
import { triggerLabel } from '../format'
import type { SchedulerJob } from '@/lib/types'

const t = (k: string, o?: Record<string, unknown>) => `${k}|${o?.hour}:${o?.minute}`

describe('triggerLabel', () => {
  it('pads a single-digit cron minute ("4:00", not "4:0")', () => {
    const job = { trigger: { type: 'cron', hour: '4', minute: '0', timezone: 'UTC' } } as unknown as SchedulerJob

    expect(triggerLabel(job, t)).toBe('scheduler.cron_daily|4:00 (UTC)')
  })

  it('keeps a two-digit or wildcard minute as it is', () => {
    const job = { trigger: { type: 'cron', hour: '3', minute: '15', timezone: 'UTC' } } as unknown as SchedulerJob
    const any = { trigger: { type: 'cron', hour: '*', minute: '*/5', timezone: 'UTC' } } as unknown as SchedulerJob

    expect(triggerLabel(job, t)).toBe('scheduler.cron_daily|3:15 (UTC)')
    expect(triggerLabel(any, t)).toBe('scheduler.cron_daily|*:*/5 (UTC)')
  })
})
