import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { RepairNav } from '../RepairNav'
import { SignCuePanel } from '../SignCuePanel'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o ? `${k}:${JSON.stringify(o)}` : k),
  }),
}))


const mockGet = vi.fn()
const mockRun = vi.fn()
const mockCancel = vi.fn()
const mockClean = vi.fn()
vi.mock('@/api/system/repair', () => ({
  getSignCues: () => mockGet(),
  getDuplicateDialogue: async () => ({ scanned: false, count: 0 }),
  getLanguageAgreement: async () => ({ scanned: false, count: 0 }),
  runSignCues: (language?: string) => mockRun(language),
  cancelSignCues: () => mockCancel(),
  cleanSignCues: (items: unknown[]) => mockClean(items),
}))

const sign = (position: number, text: string, confidence: 'strong' | 'possible', start = 60000) => ({
  position,
  start_ms: start,
  end_ms: start + 5000,
  text,
  confidence,
  reason: confidence === 'strong' ? 'repeated+spans_speech' : 'over_speech',
  under: 'Das ist der Satz',
})

const finding = (over: Record<string, unknown> = {}) => ({
  video: '/tv/Show/Show - S01E06.mkv',
  sidecar: '/tv/Show/Show - S01E06.de.srt',
  language: 'de',
  cues: 400,
  strong: 2,
  possible: 1,
  sha256: 'a'.repeat(64),
  signs: [sign(10, 'Sakai', 'strong'), sign(20, 'Sakai', 'strong', 120000), sign(30, 'Hornbär', 'possible', 180000)],
  ...over,
})

const idleJob = {
  running: false, done: 0, total: 0, files_read: 0, cancel_requested: false,
  started_at: null, finished_at: null, error: '',
}

const result = (findings: unknown[], over: Record<string, unknown> = {}) => ({
  count: findings.length, strong: 2, possible: 1, files: 50, videos: 20, findings,
  scanned: true, finished_at: '2026-12-06T10:00:00+00:00', job: idleJob, ...over,
})

function renderPanel(qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  return render(
    <QueryClientProvider client={qc}>
      <SignCuePanel language="de" />
    </QueryClientProvider>,
  )
}

describe('SignCuePanel', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockRun.mockResolvedValue(undefined)
    mockClean.mockResolvedValue({ cleaned: 1 })
  })

  it('says so when nothing was scanned yet', async () => {
    mockGet.mockResolvedValue(result([], { scanned: false, finished_at: null }))
    renderPanel()
    expect(await screen.findByText('repair.sign_cues.never_scanned')).toBeInTheDocument()
  })

  it('lists the signs of a file with their confidence and ticks nothing by itself', async () => {
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel()
    expect(await screen.findByText('Show - S01E06.de.srt')).toBeInTheDocument()
    expect(screen.getAllByText('Sakai')).toHaveLength(2)
    expect(screen.getByText('Hornbär')).toBeInTheDocument()
    screen.getAllByRole('checkbox').forEach((box) => expect(box).not.toBeChecked())
    expect(screen.getByRole('button', { name: /repair.sign_cues.clean/ })).toBeDisabled()
  })

  it('ticking a file picks its strong signs only', async () => {
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel()
    fireEvent.click(await screen.findByLabelText('Show - S01E06.de.srt'))
    expect(screen.getByLabelText('Sakai 1:00')).toBeChecked()
    expect(screen.getByLabelText('Sakai 2:00')).toBeChecked()
    expect(screen.getByLabelText('Hornbär 3:00')).not.toBeChecked()
  })

  it('sends the picked positions with the hash of the file after the confirmation', async () => {
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel()
    fireEvent.click(await screen.findByLabelText('Show - S01E06.de.srt'))
    fireEvent.click(screen.getByLabelText('Hornbär 3:00'))
    fireEvent.click(screen.getByRole('button', { name: /repair.sign_cues.clean/ }))
    expect(mockClean).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByText('repair.sign_cues.confirm_button'))
    await waitFor(() => expect(mockClean).toHaveBeenCalledTimes(1))
    expect(mockClean).toHaveBeenCalledWith([
      {
        path: '/tv/Show/Show - S01E06.de.srt',
        positions: expect.arrayContaining([10, 20, 30]),
        sha256: 'a'.repeat(64),
      },
    ])
    expect(mockClean.mock.calls[0][0][0].positions).toHaveLength(3)
  })

  it('hides a cleaned file from the list', async () => {
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel()
    fireEvent.click(await screen.findByLabelText('Show - S01E06.de.srt'))
    fireEvent.click(screen.getByRole('button', { name: /repair.sign_cues.clean/ }))
    fireEvent.click(await screen.findByText('repair.sign_cues.confirm_button'))
    await waitFor(() => expect(screen.queryByText('Show - S01E06.de.srt')).not.toBeInTheDocument())
    expect(screen.getByTestId('sign-cue-result')).toBeInTheDocument()
  })

  it('keeps a file in the list when the backend skipped it', async () => {
    mockClean.mockResolvedValue({ changed: 1 })
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel()
    fireEvent.click(await screen.findByLabelText('Show - S01E06.de.srt'))
    fireEvent.click(screen.getByRole('button', { name: /repair.sign_cues.clean/ }))
    fireEvent.click(await screen.findByText('repair.sign_cues.confirm_button'))
    await waitFor(() => expect(screen.getByTestId('sign-cue-result')).toBeInTheDocument())
    expect(screen.getByText('Show - S01E06.de.srt')).toBeInTheDocument()
  })

  it('starts a scan for the chosen language', async () => {
    mockGet.mockResolvedValue(result([]))
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'repair.sign_cues.scan' }))
    await waitFor(() => expect(mockRun).toHaveBeenCalledWith('de'))
  })

  it('discards positions and the open confirmation when the file hash changes', async () => {
    const qc = new QueryClient()
    mockGet.mockResolvedValue(result([finding()]))
    renderPanel(qc)
    fireEvent.click(await screen.findByLabelText('Show - S01E06.de.srt'))
    fireEvent.click(screen.getByRole('button', { name: /repair.sign_cues.clean/ }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    qc.setQueryData(['repair-sign-cues'], result([finding({ sha256: 'b'.repeat(64) })]))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.getByLabelText('Sakai 1:00')).not.toBeChecked()
    expect(screen.getByRole('button', { name: /repair.sign_cues.clean/ })).toBeDisabled()
    expect(mockClean).not.toHaveBeenCalled()
  })

  it('does not hide skipped files when only one file was cleaned', async () => {
    mockGet.mockResolvedValue(result([finding(), finding({sidecar:'/tv/Other.de.srt'})]))
    mockClean.mockResolvedValue({ cleaned: 1, changed: 1 })
    renderPanel()
    await screen.findByLabelText('Show - S01E06.de.srt')
    fireEvent.click(screen.getByText('repair.sign_cues.pick_strong'))
    fireEvent.click(screen.getByRole('button', { name: /repair.sign_cues.clean/ }))
    fireEvent.click(await screen.findByText('repair.sign_cues.confirm_button'))
    await screen.findByTestId('sign-cue-result')
    expect(screen.getByText('repair.sign_cues.partial')).toBeInTheDocument()
    expect(screen.getByLabelText('Other.de.srt')).not.toBeChecked()
  })

  it('uses the scan already fetched by the navigation and updates its badge', async () => {
    const qc = new QueryClient()
    mockGet.mockResolvedValue(result([finding()]))
    const view = (show: boolean) => (
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <RepairNav />
          {show && <SignCuePanel language="de" />}
        </MemoryRouter>
      </QueryClientProvider>
    )
    const { rerender } = render(view(false))
    const badge = await screen.findByTestId('repair-nav-count-sign-cues')
    expect(badge).toHaveTextContent('1')
    rerender(view(true))
    await screen.findByText('Show - S01E06.de.srt')
    expect(mockGet).toHaveBeenCalledTimes(1)
    qc.setQueryData(['repair-sign-cues'], result([]))
    await waitFor(() => expect(badge).toHaveTextContent('0'))
  })
})
