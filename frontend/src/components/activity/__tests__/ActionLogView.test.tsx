import { describe, it, expect, vi, beforeAll, beforeEach } from 'vitest'
import { act, render, screen, fireEvent, within } from '@testing-library/react'
import i18n from '@/i18n'
import type { ActionLogEntry, ActionLogQuery } from '@/api/system/activity'

const queries: ActionLogQuery[] = []

function entry(over: Partial<ActionLogEntry>): ActionLogEntry {
  return {
    id: 1,
    event_type: 'cleanup',
    action: 'signs_cleaned',
    group: 'cleanup',
    status: 'success',
    trigger: 'schedule',
    job_id: null,
    job_run_id: null,
    file_path: "/tv/Hell's Paradise/Season 01/Hell's Paradise - S01E03.de.srt",
    subject_title: "Hell's Paradise",
    episode_label: 'S01E03',
    series_id: 1,
    movie_id: null,
    episode_id: null,
    standalone_series_id: null,
    standalone_movie_id: null,
    instance_name: null,
    language: 'de',
    summary_key: 'signs_cleaned',
    params: null,
    details: null,
    undo: null,
    created_at: new Date().toISOString(),
    ...over,
  }
}

const ENTRIES: ActionLogEntry[] = [
  entry({
    id: 1,
    undo: {
      kind: 'sub_bak', ref: '/x.bak', expires_at: '2027-01-10T12:00:00Z',
      undone_at: null, expired: false, available: true,
    },
  }),
  entry({
    id: 2, action: 'audio_cleaned', summary_key: 'audio_cleaned', group: 'cleanup', trigger: 'manual',
    subject_title: 'One Piece', episode_label: 'S01E10',
    undo: {
      kind: 'remux_bak', ref: '/b', expires_at: '2026-01-01T00:00:00Z',
      undone_at: null, expired: true, available: false,
    },
  }),
  entry({
    id: 3, action: 'searched', summary_key: 'searched', group: 'scan', file_path: null,
    subject_title: null, episode_label: null, language: null,
    details: { processed: 87, found: 12, failed: 75 },
  }),
]

vi.mock('@/hooks/useSystemApi', () => ({
  useActionLog: (q: ActionLogQuery) => {
    queries.push(q)
    return { data: { data: ENTRIES, page: 1, per_page: 50, total: 3, total_pages: 1 }, isLoading: false }
  },
  useActionLogFacets: () => ({
    data: {
      all_groups: ['download', 'translation', 'extraction', 'cleanup', 'delete', 'scan', 'sync', 'repair', 'other'],
      groups: [], actions: [], triggers: [],
      series: [{ series_id: 1, instance_name: null, title: "Hell's Paradise", count: 2 }],
    },
  }),
}))

vi.mock('@/pages/History', () => ({
  HistoryPage: () => <div data-testid="history-page-content">Downloads</div>,
}))

import { ActionLogView } from '../ActionLogView'

describe('ActionLogView', () => {
  beforeAll(async () => {
    await i18n.changeLanguage('de')
  })
  beforeEach(() => {
    queries.length = 0
  })

  it('renders "Title · episode: what happened" with the trigger pill', () => {
    render(<ActionLogView />)
    const row = screen.getByTestId('action-row-1')
    expect(row).toHaveTextContent("Hell's Paradise · S01E03: Schild-Zeilen entfernt")
    expect(within(row).getByTestId('trigger-pill')).toHaveTextContent('Automatik')
    expect(screen.getByTestId('action-row-2')).toHaveTextContent('Manuell')
  })

  it('renders search runs without a subject, with their counts', () => {
    render(<ActionLogView />)
    const row = screen.getByTestId('action-row-3')
    expect(row).toHaveTextContent('Suche abgeschlossen')
    expect(row).toHaveTextContent('87 geprüft · 12 gefunden · 75 fehlgeschlagen')
  })

  it('shows the undo slot by undo state', () => {
    render(<ActionLogView />)
    const undo = within(screen.getByTestId('action-row-1')).getByTestId('undo-button')
    expect(undo).toHaveTextContent('Rückgängig · bis 10.01.')
    expect(undo).toBeDisabled()
    expect(screen.getByTestId('action-row-2')).toHaveTextContent('Frist abgelaufen')
    expect(screen.getByTestId('action-row-3')).toHaveTextContent('nichts rückgängig zu machen')
  })

  it('asks for confirmation with the text of the undo kind once undo is wired', () => {
    const onUndo = vi.fn()
    render(<ActionLogView onUndo={onUndo} />)
    fireEvent.click(within(screen.getByTestId('action-row-1')).getByTestId('undo-button'))
    const confirm = screen.getByTestId('undo-confirm-1')
    expect(confirm).toHaveTextContent('Vorherige Version wiederherstellen?')
    expect(confirm).toHaveTextContent("Hell's Paradise - S01E03.de.srt")
    fireEvent.click(within(confirm).getByText('Wiederherstellen'))
    expect(onUndo).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }))
  })

  it('filters by group chip, series, trigger and text', () => {
    vi.useFakeTimers()
    render(<ActionLogView />)
    fireEvent.click(screen.getByTestId('group-chip-cleanup'))
    expect(queries.at(-1)?.groups).toEqual(['cleanup'])
    fireEvent.change(screen.getByTestId('series-filter'), { target: { value: '1|' } })
    expect(queries.at(-1)?.seriesId).toBe(1)
    fireEvent.change(screen.getByTestId('trigger-filter'), { target: { value: 'automatic' } })
    expect(queries.at(-1)?.triggers).toEqual(['schedule', 'automation', 'webhook'])
    fireEvent.change(screen.getByTestId('text-filter'), { target: { value: 'hell' } })
    act(() => { vi.advanceTimersByTime(400) })
    vi.useRealTimers()
    expect(queries.at(-1)?.q).toBe('hell')
    fireEvent.click(screen.getByTestId('group-chip-all'))
    expect(queries.at(-1)?.groups).toEqual([])
  })

  it('expands a row to show its details', () => {
    render(<ActionLogView />)
    expect(screen.queryByTestId('action-details-3')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('action-summary-3'))
    expect(screen.getByTestId('action-details-3')).toHaveTextContent('found')
  })

  it('keeps the download history with its rollback reachable', () => {
    render(<ActionLogView />)
    fireEvent.click(screen.getByTestId('downloads-link'))
    expect(screen.getByTestId('history-page-content')).toBeInTheDocument()
    fireEvent.click(screen.getByTestId('back-to-log'))
    expect(screen.getByTestId('action-row-1')).toBeInTheDocument()
  })
})
