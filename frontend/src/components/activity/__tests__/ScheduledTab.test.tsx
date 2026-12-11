import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import type { SchedulerJob } from '@/lib/types'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, unknown>) =>
      opts && 'n' in opts ? `${key}|${opts.n}` : key,
  }),
}))

let jobs: SchedulerJob[] = []
const pause = vi.fn()
const resume = vi.fn()

vi.mock('@/hooks/useSchedulerJobs', () => ({
  useSchedulerJobs: () => ({ data: { jobs }, isLoading: false, isError: false }),
}))
vi.mock('@/hooks/useSchedulerMutations', () => ({
  useSchedulerMutations: () => ({
    pause: { mutate: pause, isPending: false },
    resume: { mutate: resume, isPending: false },
  }),
}))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

import { ScheduledTab } from '../ScheduledTab'
import { sortByNextRun } from '@/pages/Settings/scheduler/format'

const inMinutes = (m: number) => new Date(Date.now() + m * 60_000).toISOString()

function job(id: string, over: Partial<SchedulerJob> = {}): SchedulerJob {
  return {
    id,
    description: '',
    owner_module: 'x',
    trigger: { type: 'interval', seconds: 86400 },
    trigger_is_default: true,
    paused: false,
    next_run_time: inMinutes(60),
    last_run: null,
    stats_7d: {} as SchedulerJob['stats_7d'],
    ...over,
  } as SchedulerJob
}

describe('ScheduledTab', () => {
  beforeEach(() => {
    pause.mockReset()
    resume.mockReset()
  })

  it('sorts by next run, paused jobs last', () => {
    const sorted = sortByNextRun([
      job('later', { next_run_time: inMinutes(100) }),
      job('paused', { paused: true, next_run_time: null }),
      job('soon', { next_run_time: inMinutes(23) }),
    ])

    expect(sorted.map((j) => j.id)).toEqual(['soon', 'later', 'paused'])
  })

  it('shows next run with its interval and the last run with status and reason', () => {
    jobs = [
      job('subtitle_health_sweep', {
        next_run_time: inMinutes(23),
        last_run: {
          started_at: null,
          finished_at: new Date().toISOString(),
          duration_ms: 1000,
          status: 'timeout_abandoned',
          error_type: 'Timeout',
          error_msg: 'gave up after 60 min',
        },
      }),
    ]
    render(<ScheduledTab />)

    const row = screen.getByTestId('scheduled-row-subtitle_health_sweep')
    expect(within(row).getByText('scheduler.jobs.subtitle_health_sweep.name')).toBeInTheDocument()
    expect(within(row).getByText('scheduler.in_minutes|23')).toBeInTheDocument()
    expect(within(row).getByText('scheduler.every_hours|24')).toBeInTheDocument()
    expect(within(row).getByText('scheduler.status.timeout_abandoned')).toBeInTheDocument()
    expect(within(row).getByText(/gave up after 60 min/)).toBeInTheDocument()
  })

  it('pauses a running schedule and resumes a paused one', () => {
    jobs = [job('wanted_search'), job('upgrade_scan', { paused: true, next_run_time: null })]
    render(<ScheduledTab />)

    const active = screen.getByTestId('scheduled-row-wanted_search')
    fireEvent.click(within(active).getByRole('button', { name: 'scheduler.pause' }))
    expect(pause).toHaveBeenCalledTimes(1)

    const paused = screen.getByTestId('scheduled-row-upgrade_scan')
    expect(within(paused).getByText('scheduler.paused')).toBeInTheDocument()
    fireEvent.click(within(paused).getByRole('button', { name: 'scheduler.resume' }))
    expect(resume).toHaveBeenCalledTimes(1)
  })
})
