import { describe, it, expect, vi } from 'vitest'
import { render, screen, within } from '@testing-library/react'
import type { ActionStats } from '@/api/client'
import { ActionStatsSection } from '../ActionStatsSection'

vi.mock('react-i18next', () => ({
  useTranslation: (ns: string) => ({
    t: (k: string, o?: Record<string, unknown>) => {
      const key = `${ns}:${k}`
      if (o && 'type' in o) return `${key}(${String(o.type)})`
      if (o && 'count' in o) return `${key}(${String(o.count)})`
      return key
    },
  }),
}))

vi.mock('@/components/statistics/ActionGroupChart', () => ({
  ActionGroupChart: ({ dates }: { dates: string[] }) => <div data-testid="group-chart">{dates.length}</div>,
}))

const data: ActionStats = {
  range: '7d',
  total: 9,
  failed: 1,
  by_group: { download: 5, cleanup: 3, other: 1 },
  by_action: [
    { action: 'downloaded', group: 'download', legacy: false, count: 5, failed: 1, triggers: { schedule: 3, manual: 2 } },
    { action: 'hi_removed', group: 'cleanup', legacy: false, count: 2, failed: 0, triggers: { automation: 2 } },
    { action: 'cleanup', group: 'cleanup', legacy: true, count: 1, failed: 0, triggers: { unknown: 1 } },
    { action: 'made_up', group: 'nonsense', legacy: false, count: 1, failed: 0, triggers: { unknown: 1 } },
  ],
  by_trigger: { schedule: 3, manual: 2, automation: 2, unknown: 2 },
  by_job: { wanted_search: 3 },
  daily: { dates: ['2026-12-10', '2026-12-11'], groups: { download: [2, 3] } },
}

describe('ActionStatsSection', () => {
  it('shows a tile per category that has actions, in its category colour', () => {
    render(<ActionStatsSection data={data} />)
    expect(within(screen.getByTestId('group-download')).getByText('5')).toBeInTheDocument()
    expect(screen.getByTestId('group-download').querySelector('[data-category="download"]')).not.toBeNull()
    expect(screen.getByTestId('group-cleanup')).toBeInTheDocument()
    expect(screen.queryByTestId('group-translation')).not.toBeInTheDocument()
    expect(screen.getByText('statistics:actions.failed_count(1)')).toBeInTheDocument()
    expect(screen.getByTestId('group-chart')).toHaveTextContent('2')
  })

  it('lists each action with its triggers, named like the history', () => {
    render(<ActionStatsSection data={data} />)
    const row = screen.getByText('activity:history.log.summary.downloaded').closest('tr')!
    const cells = within(row).getAllByRole('cell').map((c) => c.textContent)
    // action, category, total, schedule, automation, webhook, manual, unknown, failed
    expect(cells.slice(2)).toEqual(['5', '3', '–', '–', '2', '–', '1'])
    expect(within(screen.getByTestId('trigger-unknown')).getByText('statistics:actions.trigger_unknown')).toBeInTheDocument()
  })

  it('shows old rows by their old type and unknown groups as other', () => {
    render(<ActionStatsSection data={data} />)
    expect(screen.getByText('statistics:actions.legacy_type(cleanup)')).toBeInTheDocument()
    const odd = screen.getByText('activity:history.log.summary.made_up').closest('tr')!
    expect(odd.querySelector('[data-category="other"]')).not.toBeNull()
  })

  it('says so when nothing was recorded', () => {
    render(<ActionStatsSection data={{ ...data, total: 0, by_action: [], by_group: {} }} />)
    expect(screen.getByText('statistics:actions.empty')).toBeInTheDocument()
  })
})
