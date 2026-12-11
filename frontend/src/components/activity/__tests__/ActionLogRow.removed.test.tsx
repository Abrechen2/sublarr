import { describe, it, expect } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import i18n from '@/i18n'
import { ActionLogRow } from '../ActionLogRow'
import type { ActionLogEntry } from '@/api/system/activity'

const base: ActionLogEntry = {
  id: 7,
  event_type: 'cleanup',
  action: 'foreign_tracks_stripped',
  group: 'cleanup',
  status: 'success',
  trigger: 'schedule',
  job_id: null,
  job_run_id: null,
  file_path: '/tv/Show/Show - S01E01.mkv',
  subject_title: 'Show',
  episode_label: 'S01E01',
  series_id: null,
  movie_id: null,
  episode_id: null,
  standalone_series_id: null,
  standalone_movie_id: null,
  instance_name: null,
  language: null,
  summary_key: 'foreign_tracks_stripped_n',
  params: { count: 3 },
  details: { removed: [{ index: 2, language: 'ja' }, { index: 3, language: 'ru' }, { index: 4, language: 'en' }] },
  undo: null,
  created_at: new Date().toISOString(),
}

describe('ActionLogRow removed tracks', () => {
  it('names the removed subtitle languages instead of printing raw JSON', async () => {
    await i18n.changeLanguage('en')
    render(<ActionLogRow entry={base} />)
    fireEvent.click(screen.getByTestId('action-summary-7'))
    const details = screen.getByTestId('action-details-7')
    expect(details).toHaveTextContent('Removed tracks')
    expect(details).toHaveTextContent('Japanese (ja), Russian (ru), English (en)')
    expect(details).not.toHaveTextContent('"index"')
  })
})
