import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import type { JobStatRow } from '@/api/client'
import { JobStatsSection } from '../JobStatsSection'
import { fmtMs } from '../format'

vi.mock('react-i18next', () => ({
  useTranslation: (ns: string) => ({
    t: (k: string, o?: { count?: number; defaultValue?: string }) => {
      // Known result keys are translated; others fall back to their default.
      if (k === 'jobs.result.found') return `${o?.count} found`
      if (k.startsWith('scheduler.jobs.') && o?.defaultValue) return `name:${k.split('.')[2]}`
      if (o?.defaultValue !== undefined && k.startsWith('jobs.result.')) return o.defaultValue
      return `${ns}:${k}`
    },
  }),
}))

const base: JobStatRow = {
  job_id: 'wanted_search',
  runs: 12,
  ok: 10,
  failed: 1,
  skipped: 1,
  avg_duration_ms: 65_000,
  last_started_at: '2026-12-11T10:00:00+00:00',
  last_status: 'ok',
  last_result: { found: 12, processed: 40 },
  result_totals: { found: 80 },
}

describe('JobStatsSection', () => {
  it('shows runs, failures, duration and what the runs reported', () => {
    render(<JobStatsSection jobs={[base]} actionsByJob={{ wanted_search: 33 }} />)
    const row = screen.getByTestId('job-wanted_search')
    expect(within(row).getByText('name:wanted_search')).toBeInTheDocument()
    expect(row.querySelector('[data-category="download"]')).not.toBeNull()
    const cells = within(row).getAllByRole('cell').map((c) => c.textContent)
    expect(cells.slice(1)).toEqual(['12', '1', '1', '1 min 5 s', '12 found · processed: 40', '80 found', '33'])
  })

  it('shows a dash for a job without results or actions', () => {
    render(
      <JobStatsSection
        jobs={[{ ...base, job_id: 'stats_rollup', failed: 0, skipped: 0, last_result: null, result_totals: {} }]}
        actionsByJob={{}}
      />,
    )
    const cells = within(screen.getByTestId('job-stats_rollup')).getAllByRole('cell').map((c) => c.textContent)
    expect(cells.slice(5)).toEqual(['–', '–', '–'])
  })

  it('says so when no job ran', () => {
    render(<JobStatsSection jobs={[]} actionsByJob={{}} />)
    expect(screen.getByText('statistics:jobs.empty')).toBeInTheDocument()
  })

  it('formats durations', () => {
    expect(fmtMs(250)).toBe('250 ms')
    expect(fmtMs(2500)).toBe('2.5 s')
    expect(fmtMs(3_720_000)).toBe('1 h 2 min')
  })
})
