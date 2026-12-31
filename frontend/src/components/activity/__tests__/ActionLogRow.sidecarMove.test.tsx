import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import i18n from '@/i18n'
import type { ActionLogEntry } from '@/api/system/activity'

vi.mock('@/hooks/useSystemApi', () => ({
  useUndoPreflight: () => ({ data: { available: true } }),
}))

import { ActionLogRow } from '../ActionLogRow'

// What services/sidecar_move.py records: file_path is where the subtitle is now,
// undo_ref the place it came from.
const moved: ActionLogEntry = {
  id: 9,
  event_type: 'repair',
  action: 'sidecar_moved',
  group: 'repair',
  status: 'success',
  trigger: 'manual',
  job_id: null,
  job_run_id: null,
  file_path: '/tv/Show/Season 01/Show - S01E12.de.srt',
  subject_title: 'Show',
  episode_label: 'S01E12',
  series_id: 1,
  movie_id: null,
  episode_id: null,
  standalone_series_id: null,
  standalone_movie_id: null,
  instance_name: null,
  language: 'de',
  summary_key: 'sidecar_moved',
  params: { from: 'Show - S02E12.de.srt', to: 'Show - S01E12.de.srt' },
  details: null,
  undo: {
    kind: 'sidecar_move', ref: '/tv/Show/Season 01/Show - S02E12.de.srt',
    expires_at: '2099-01-10T12:00:00Z', undone_at: null, expired: false, available: true,
  },
  created_at: new Date().toISOString(),
}

function openConfirm() {
  const onUndo = vi.fn()
  render(<ActionLogRow entry={moved} onUndo={onUndo} />)
  fireEvent.click(screen.getByTestId('undo-button'))
  return { confirm: screen.getByTestId('undo-confirm-9'), onUndo }
}

describe('ActionLogRow sidecar_move undo', () => {
  it('asks to move the subtitle back, in English', async () => {
    await i18n.changeLanguage('en')
    const { confirm, onUndo } = openConfirm()
    expect(confirm).not.toHaveTextContent('history.log.undo')
    expect(confirm).toHaveTextContent('Move the subtitle back?')
    expect(confirm).toHaveTextContent('Show - S01E12.de.srt')
    fireEvent.click(within(confirm).getByText('Move back'))
    expect(onUndo).toHaveBeenCalledWith(expect.objectContaining({ id: 9 }))
  })

  it('asks to move the subtitle back, in German', async () => {
    await i18n.changeLanguage('de')
    const { confirm } = openConfirm()
    expect(confirm).not.toHaveTextContent('history.log.undo')
    expect(confirm).toHaveTextContent('Untertitel zurückverschieben?')
    expect(confirm).toHaveTextContent('Show - S01E12.de.srt')
    expect(within(confirm).getByText('Zurückverschieben')).toBeInTheDocument()
  })
})
