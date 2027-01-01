// What the user is told, and shown, after a restore or an undo.
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import i18n from '@/i18n'
import { deleteSubtitles } from '@/api/library'
import type { ActionLogEntry } from '@/api/system/activity'
import { ActionLogRow } from '@/components/activity/ActionLogRow'
import { TrashPage } from '@/pages/Trash'
import { useActionUndo } from '../useActionUndo'

const { mockGet, mockPost, mockDelete, toast } = vi.hoisted(() => ({
  mockGet: vi.fn(), mockPost: vi.fn(), mockDelete: vi.fn(), toast: vi.fn(),
}))
vi.mock('@/api/core', () => ({ api: { get: mockGet, post: mockPost, delete: mockDelete } }))
vi.mock('@/components/shared/Toast', () => ({ toast }))

const MOVED = {
  id: 73,
  event_type: 'repair',
  group: 'repair',
  action: 'sidecar_moved',
  summary_key: 'sidecar_moved',
  status: 'success',
  trigger: 'manual',
  file_path: '/tv/Show.S01E06.de.ass',
  subject_title: 'Show',
  language: 'de',
  params: { from: 'Show.S01E05.de.ass', to: 'Show.S01E06.de.ass' },
  undo: {
    kind: 'sidecar_move', ref: '/tv/Show.S01E05.de.ass',
    expires_at: null, undone_at: null, expired: false, available: true,
  },
  created_at: '2026-12-01T12:00:00Z',
} as unknown as ActionLogEntry

const TRASH = {
  sidecar_batches: [{
    batch_id: 'batch', created_at: null, expires_at: null, file_count: 2, size_bytes: 10,
    series_name: 'Show', language: 'de', files: ['Show.S01E05.de.ass', 'Show.S01E06.de.ass'],
  }],
  mkv_backups: [],
  total_size_bytes: 10,
  retention: { subtitle_trash_days: 30, mkv_backup_days: 7 },
}

let qc: QueryClient
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={qc}>{children}</QueryClientProvider>
)

beforeEach(async () => {
  await i18n.changeLanguage('en')
  for (const mock of [mockGet, mockPost, mockDelete, toast]) mock.mockReset()
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})

describe('restoring a trash batch', () => {
  async function restore(answer: { restored: number; failed: number }) {
    mockGet.mockResolvedValue({ data: TRASH })
    mockPost.mockResolvedValue({ data: answer })
    render(<TrashPage />, { wrapper })
    fireEvent.click(await screen.findByTitle(i18n.t('common:trash.restore_btn')))
    await waitFor(() => expect(toast).toHaveBeenCalled())
  }

  it('reports an error when no file came back', async () => {
    await restore({ restored: 0, failed: 2 })
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('Not restored: 2'), 'error')
  })

  it('reports both counts when only some files came back', async () => {
    await restore({ restored: 1, failed: 1 })
    expect(toast).toHaveBeenCalledWith(expect.stringMatching(/1 subtitles restored, 1 not/), 'error')
  })

  it('reports success when every file came back', async () => {
    await restore({ restored: 2, failed: 0 })
    expect(toast).toHaveBeenCalledWith('2 subtitles restored')
  })
})

it('throws when the server could not move a subtitle to the trash', async () => {
  mockDelete.mockResolvedValue({ data: { deleted: [], failed: [{ path: '/tv/a.srt', error: 'read-only' }] } })
  await expect(deleteSubtitles(['/tv/a.srt'])).rejects.toThrow('read-only')
})

it('reloads the trash after an undo took a batch out of it', async () => {
  qc.setQueryData(['trash'], TRASH)
  const entry = { ...MOVED, undo: { ...MOVED.undo, kind: 'trash_batch' } } as ActionLogEntry
  mockPost.mockResolvedValue({ status: 200, data: { status: 'undone', entry } })
  const { result } = renderHook(() => useActionUndo(), { wrapper })

  await act(async () => { await result.current.undo(entry) })

  expect(qc.getQueryState(['trash'])?.isInvalidated).toBe(true)
})

describe('confirming an undo', () => {
  function open() {
    const onUndo = vi.fn()
    const view = render(<ActionLogRow entry={MOVED} onUndo={onUndo} />, { wrapper })
    fireEvent.click(screen.getByTestId('undo-button'))
    return { onUndo, view }
  }
  const go = () => screen.queryByRole('button', { name: 'Move back' })

  it('waits for the check before it can be sent', async () => {
    let answer: (value: unknown) => void = () => undefined
    mockGet.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    const { onUndo } = open()

    fireEvent.click(go()!)
    expect(onUndo).not.toHaveBeenCalled()

    await act(async () => answer({ data: { available: true } }))
    await waitFor(() => expect(go()).toBeEnabled())
    fireEvent.click(go()!)
    expect(onUndo).toHaveBeenCalledWith(MOVED)
  })

  it('does not trust the answer of an earlier check', async () => {
    qc.setQueryData(['activity', 'undo-preflight', MOVED.id], { available: true })
    let answer: (value: unknown) => void = () => undefined
    mockGet.mockImplementation(() => new Promise((resolve) => { answer = resolve }))
    open()
    expect(go()).toBeDisabled()

    await act(async () => answer({ data: { available: false, code: 'video_missing' } }))
    expect(await screen.findByTestId('undo-blocked')).toHaveTextContent('renamed or removed')
    expect(go()).toBeNull()
  })

  it('stays closed when the check itself fails', async () => {
    mockGet.mockRejectedValue(new Error('offline'))
    open()
    expect(await screen.findByTestId('undo-check-failed')).toBeInTheDocument()
    expect(go()).toBeDisabled()
  })
})
