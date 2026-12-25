import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { RunningTask } from '@/hooks/useRunningTasks'
import type { RecentJob, WaitingTasks } from '@/hooks/useActivityNow'

// The t mock renders "key|json(options)" so the tests can see which string
// and which values a line uses, independent of the DE/EN wording.
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, unknown>) => {
      const rest = opts ? Object.fromEntries(Object.entries(opts).filter(([k]) => k !== 'defaultValue')) : {}
      return Object.keys(rest).length ? `${key}|${JSON.stringify(rest)}` : key
    },
  }),
}))

let failed = false
let running: RunningTask[] = []
let waiting: WaitingTasks | undefined
let recent: RecentJob[] = []
const cancelMutate = vi.fn()

vi.mock('@/hooks/useRunningTasks', () => ({
  useRunningTasks: () => ({ data: { tasks: running }, isError: failed }),
}))
vi.mock('@/hooks/useActivityNow', () => ({
  useWaitingTasks: () => ({ data: waiting }),
  useRecentJobs: () => ({ data: { jobs: recent }, isError: failed }),
}))
vi.mock('@/hooks/useApi', () => ({
  useCancelJob: () => ({ mutate: cancelMutate, isPending: false }),
}))

import { NowTab } from '../NowTab'

const EMPTY_WAITING: WaitingTasks = {
  automation: { total: 0, items: [] },
  translations: { total: 0, items: [] },
  batches: [],
}

function renderTab() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <NowTab />
    </QueryClientProvider>,
  )
}

describe('NowTab', () => {
  beforeEach(() => {
    failed = false
    running = []
    waiting = EMPTY_WAITING
    recent = []
    cancelMutate.mockReset()
  })

  it('shows the active episode, direction, engine and per-job line count', () => {
    running = [{ id: 'translation', total: 1, done: 0, started_at: null, dry_run: false,
      items: [{ series_title: 'North', season_episode: 'S01E02', kind: 'episode', year: null,
        source: 'en', target: 'de', backend: 'ollama', model: 'local', done: 7, total: 20 }] }]
    renderTab()
    const card = within(screen.getByTestId('now-running-translation'))
    for (const text of ['North', 'S01E02', 'en', 'de']) expect(card.getByText(text)).toBeInTheDocument()
    expect(card.getByText(/ollama · local · now.lines/)).toHaveTextContent('"done":7,"total":20')
  })

  it('shows incomplete data instead of reporting idle queues during an outage', () => {
    failed = true
    waiting = { ...EMPTY_WAITING, partial: true, batches: [{ id: 'batch_probe', remaining: 1, total: 3 }] }
    renderTab()
    expect(screen.getAllByText('now.unavailable')).toHaveLength(2)
    expect(screen.getByText('now.partial')).toBeInTheDocument()
    expect(screen.getByText(/now.batch_left/)).toBeInTheDocument()
    expect(screen.queryByText(/now.nothing_/)).toBeNull()
  })

  it('says so when nothing runs, waits or has finished', () => {
    renderTab()

    expect(screen.getByText('now.nothing_running')).toBeInTheDocument()
    expect(screen.getByText('now.nothing_waiting')).toBeInTheDocument()
    expect(screen.getByText('now.nothing_recent')).toBeInTheDocument()
  })

  it('shows each running task with progress and who started it', () => {
    running = [
      { id: 'stream_sweep', done: 214, total: 500, started_at: null, dry_run: false, trigger: 'manual' },
      { id: 'wanted_search', done: null, total: null, started_at: null, dry_run: false, trigger: 'auto' },
      { id: 'translation', done: 0, total: 1, started_at: null, dry_run: false, trigger: null },
    ]
    renderTab()

    const sweep = screen.getByTestId('now-running-stream_sweep')
    expect(within(sweep).getByText('running_tasks.task.stream_sweep')).toBeInTheDocument()
    expect(within(sweep).getByText(/now\.progress\|\{"done":214,"total":500\}/)).toBeInTheDocument()
    expect(within(sweep).getByText('now.trigger.manual')).toBeInTheDocument()
    expect(within(screen.getByTestId('now-running-wanted_search')).getByText('now.trigger.auto')).toBeInTheDocument()
    const translation = screen.getByTestId('now-running-translation')
    expect(within(translation).queryByText(/now\.trigger/)).toBeNull()
    // A count of parallel jobs, not "0 of 1" progress.
    expect(within(translation).getByText('now.count|{"count":1}')).toBeInTheDocument()
    expect(within(translation).queryByText(/now\.progress/)).toBeNull()
  })

  it('lists the automation queue with its total and how many more there are', () => {
    waiting = {
      ...EMPTY_WAITING,
      automation: {
        total: 41,
        items: [
          {
            id: 1,
            task_type: 'sidecar_translate',
            title: "Hell's Paradise",
            series_title: "Hell's Paradise",
            season_episode: 'S01E05',
            kind: 'episode',
            year: 2023,
            error: null,
            file_name: 'S01E05.en.ass',
            target_language: 'de',
            source_language: 'en',
            state: 'pending',
            attempt_count: 0,
            next_retry_at: null,
            created_at: null,
          },
        ],
      },
      batches: [{ id: 'batch_search', remaining: 7, total: 10 }],
    }
    renderTab()

    const section = screen.getByTestId('now-waiting')
    expect(within(section).getByText('now.waiting|{"count":41}')).toBeInTheDocument()
    const row = within(section).getByText("Hell's Paradise (2023)").closest('tr') as HTMLElement
    expect(within(row).getByText('S01E05')).toBeInTheDocument()
    expect(within(row).getByText('now.task_name.sidecar_translate')).toBeInTheDocument()
    expect(within(row).getByText('de')).toBeInTheDocument()
    expect(within(section).getByText('now.and_more|{"count":40}')).toBeInTheDocument()
    expect(within(section).getByText(/now\.batch_left\|\{"remaining":7,"total":10\}/)).toBeInTheDocument()
  })

  it('lets a queued translation job be cancelled', () => {
    waiting = {
      ...EMPTY_WAITING,
      translations: { total: 1, items: [{ id: 'abc', title: 'Show', file_name: 'ep.mkv', created_at: null }] },
    }
    renderTab()

    fireEvent.click(screen.getByRole('button', { name: 'translations.cancel_job' }))

    expect(cancelMutate).toHaveBeenCalledWith('abc', expect.any(Object))
  })

  it('remembers finished and failed jobs with the short reason', () => {
    recent = [
      {
        id: 'j1',
        status: 'failed',
        title: 'Cowboy Bebop',
        series_title: 'Cowboy Bebop',
        season_episode: 'S01E02',
        kind: 'episode',
        year: null,
        file_name: 'S01E02.en.ass',
        error: 'No source subtitle found to translate from',
        created_at: null,
        completed_at: new Date().toISOString(),
      },
      {
        id: 'j2',
        status: 'completed',
        title: '',
        series_title: 'Heat',
        season_episode: '',
        kind: 'movie',
        year: 1995,
        file_name: 'movie.en.srt',
        error: null,
        created_at: null,
        completed_at: null,
      },
    ]
    renderTab()

    const failed = screen.getByTestId('now-recent-j1')
    expect(within(failed).getByText('now.status.failed')).toBeInTheDocument()
    expect(within(failed).getByText('friendly_error.no_source')).toBeInTheDocument()
    expect(within(failed).getByText(/No source subtitle found to translate from/)).toBeInTheDocument()
    expect(within(failed).getByText('Cowboy Bebop')).toBeInTheDocument()
    expect(within(failed).getByText('S01E02')).toBeInTheDocument()
    expect(within(screen.getByTestId('now-recent-j2')).getByText('Heat (1995)')).toBeInTheDocument()
    expect(within(screen.getByTestId('now-recent-j2')).getByText('now.status.completed')).toBeInTheDocument()
  })
})
