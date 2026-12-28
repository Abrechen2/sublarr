import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { vi, it, expect, describe } from 'vitest'

const mockConvert = vi.fn()

vi.mock('@/hooks/useTranslationApi', () => ({
  useConvertSubtitleFormat: () => ({ mutate: mockConvert, isPending: false }),
}))

const stableContentData = { content: 'test content', last_modified: '2026-01-01', format: 'ass' }

vi.mock('@/hooks/useLibraryApi', () => ({
  useSubtitleContent: (file: string | null) => ({ data: file ? stableContentData : undefined }),
  useSaveSubtitle: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock('@/api/client', () => ({
  autoSyncFile: vi.fn(),
  getSyncJobStatus: vi.fn(),
  overlapFix: vi.fn(),
  timingNormalize: vi.fn(),
  mergeLines: vi.fn(),
  splitLines: vi.fn(),
  spellCheck: vi.fn(),
  removeCredits: vi.fn(),
  detectOpeningEnding: vi.fn(),
}))

vi.mock('@tanstack/react-query', async importOriginal => ({
  ...await importOriginal<typeof import('@tanstack/react-query')>(),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}))

vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

vi.mock('react-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-dom')>()
  return { ...actual, createPortal: (children: React.ReactNode) => children }
})

vi.mock('@/components/editor/SubtitlePreview', () => ({
  default: () => <div data-testid="subtitle-preview-stub" />,
}))
vi.mock('@/components/editor/SubtitleEditor', () => ({
  SubtitleEditor: ({ onContentChange }: { onContentChange?: (text: string) => void }) => (
    <button onClick={() => onContentChange?.("dirty")}>type</button>
  ),
}))
vi.mock('@/components/editor/SubtitleDiff', () => ({
  default: () => <div data-testid="subtitle-diff-stub" />,
}))
vi.mock('@/components/editor/WaveformTab', () => ({
  WaveformTab: () => <div data-testid="waveform-tab-stub" />,
}))

import { autoSyncFile, getSyncJobStatus } from '@/api/client'
import { toast } from '@/components/shared/Toast'
import SubtitleEditorModal from '../SubtitleEditorModal'

const onClose = vi.fn()

describe('SubtitleEditorModal convert', () => {
  it('renders format select and convert button in edit mode', () => {
    render(<SubtitleEditorModal filePath="/test/subtitle.ass" initialMode="edit" onClose={onClose} />)
    expect(screen.getByTestId('convert-format-select')).toBeInTheDocument()
    expect(screen.getByTestId('convert-format-btn')).toBeInTheDocument()
  })

  it('does not render convert UI in preview mode', () => {
    render(<SubtitleEditorModal filePath="/test/subtitle.ass" initialMode="preview" onClose={onClose} />)
    expect(screen.queryByTestId('convert-format-select')).not.toBeInTheDocument()
  })

  it('calls convertMut with correct target format on convert button click', () => {
    render(<SubtitleEditorModal filePath="/test/subtitle.ass" initialMode="edit" onClose={onClose} />)
    // Select VTT format then click convert
    const select = screen.getByTestId('convert-format-select')
    fireEvent.change(select, { target: { value: 'vtt' } })
    // Click convert
    fireEvent.click(screen.getByTestId('convert-format-btn'))
    expect(mockConvert).toHaveBeenCalledWith(
      { filePath: '/test/subtitle.ass', targetFormat: 'vtt' },
      expect.any(Object)
    )
  })
})

describe('Editor audio sync', () => {
  it('disables sync without video', () => {
    render(<SubtitleEditorModal filePath="/test/subtitle.ass" onClose={onClose} />)
    expect(screen.getByRole('button', { name: /Auto-Sync|auto_sync_button/i })).toBeDisabled()
  })

  it('protects unsaved text from the disk-only sync', async () => {
    const view = render(<SubtitleEditorModal filePath={null} videoPath="/v.mkv" initialMode="edit" onClose={onClose} />)
    view.rerender(<SubtitleEditorModal filePath="/test/subtitle.ass" videoPath="/v.mkv" initialMode="edit" onClose={onClose} />)
    fireEvent.click(await screen.findByText('type'))
    expect(screen.getByRole('button', { name: /Auto-Sync|auto_sync_button/i })).toBeDisabled()
  })

  it('passes the video and waits for a successful worker result', async () => {
    vi.mocked(autoSyncFile).mockResolvedValue({ job_id: 'j1', status: 'started' })
    vi.mocked(getSyncJobStatus).mockResolvedValue({ status: 'failed', error: 'rejected' })
    render(<SubtitleEditorModal filePath="/test/subtitle.ass" videoPath="/v.mkv" onClose={onClose} />)
    fireEvent.click(screen.getByRole('button', { name: /Auto-Sync|auto_sync_button/i }))
    await waitFor(() => expect(autoSyncFile).toHaveBeenCalledWith('/test/subtitle.ass', '/v.mkv'))
    await waitFor(() => expect(getSyncJobStatus).toHaveBeenCalledWith('j1'))
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.anything(), 'error'))
    expect(toast).not.toHaveBeenCalledWith(expect.anything(), 'success')
  })
})
