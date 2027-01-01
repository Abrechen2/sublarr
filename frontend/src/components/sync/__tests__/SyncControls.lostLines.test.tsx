import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mutate = vi.fn()
const toast = vi.fn()

vi.mock('@/hooks/useApi', () => ({
  useAdvancedSync: () => ({ mutate, isPending: false }),
  useVideoChapters: () => ({ data: undefined }),
}))
vi.mock('@/components/shared/Toast', () => ({ toast: (...args: unknown[]) => toast(...args) }))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { count?: number }) => (options?.count === undefined ? key : `${key} ${options.count}`),
  }),
}))
vi.mock('../StandardActions', () => ({
  StandardActions: ({ onPreview, onApply }: { onPreview: () => void; onApply: () => void }) => (
    <>
      <button onClick={onPreview}>preview</button>
      <button onClick={onApply}>apply</button>
    </>
  ),
}))

import { SyncControls } from '../SyncControls'

describe('SyncControls', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the times the API sends and names the lines that would be lost', () => {
    mutate.mockImplementation((_request, { onSuccess }) =>
      onSuccess({
        status: 'preview',
        operation: 'offset',
        events: [{ index: 1, text: 'second', before: { start: 3723004, end: 3724000 }, after: { start: 0, end: 1500 } }],
        lost_count: 1,
        lost_lines: [{ index: 0, start: 1000, end: 2000, text: 'first' }],
      }),
    )
    render(<SyncControls filePath="/m/a.de.srt" />)
    fireEvent.click(screen.getByText('preview'))
    expect(screen.getByText('1:02:03.004')).toBeInTheDocument()
    expect(screen.getByText('0:00:01.500')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('editor:sync_preview.lost 1')
    expect(screen.getByRole('alert')).toHaveTextContent('first')
  })

  it.each([
    [{ error: 'refused', lost_count: 2 }, 'sync_controls.lines_lost 2'],
    [{ error: 'File not found' }, 'File not found'],
    [undefined, 'sync_controls.sync_failed'],
  ])('says why applying was refused (case %#)', (data, message) => {
    mutate.mockImplementation((_request, { onError }) => onError({ response: { data } }))
    render(<SyncControls filePath="/m/a.de.srt" />)
    fireEvent.click(screen.getByText('apply'))
    expect(toast).toHaveBeenCalledWith(message, 'error')
  })
})
