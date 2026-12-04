import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StreamSweepPanel } from '../StreamSweepPanel';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, number>) => (o ? `${k}:${JSON.stringify(o)}` : k),
  }),
}));

const mockPreview = vi.fn();
const mockRun = vi.fn();
const mockStatus = vi.fn();
vi.mock('@/api/system/streamSweep', () => ({
  previewSweep: (...a: unknown[]) => mockPreview(...a),
  runSweep: (...a: unknown[]) => mockRun(...a),
  getSweepStatus: () => mockStatus(),
  cancelSweep: vi.fn(),
}));

const idleStatus = {
  running: false, dry_run: true, total: 0, done: 0, extracted: 0, removed: 0,
  kept_unverified: 0, skipped: 0, failed: 0, last_file: '', error: '',
  allow_extract: true, allow_remove: false,
};

function page(over: Record<string, unknown> = {}) {
  return {
    total_videos: 1, offset: 0, limit: 25, next_offset: null,
    counts: { extract: 1, extract_remove: 1, remove: 0, keep: 0, skip: 0 },
    allow_extract: true, allow_remove: false,
    videos: [{
      video: '/tv/Show/Show - S01E01.mkv', error: '', remove_blocked: '',
      tracks: [
        { stream_index: 2, sub_index: 0, language: 'ja', codec: 'ass', kind: 'full', title: '',
          action: 'extract_remove', reason: 'unwanted_language;extract_first', sidecar: null },
        { stream_index: 3, sub_index: 1, language: 'fr', codec: 'subrip', kind: 'full', title: '',
          action: 'extract', reason: 'no_sidecar', sidecar: null },
      ],
    }],
    ...over,
  };
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <StreamSweepPanel />
    </QueryClientProvider>,
  );
}

describe('StreamSweepPanel', () => {
  beforeEach(() => {
    mockPreview.mockReset();
    mockRun.mockReset();
    mockStatus.mockReset().mockResolvedValue(idleStatus);
  });

  it('previews only on demand and lists the tracks with language and action', async () => {
    mockPreview.mockResolvedValue(page());
    renderPanel();
    expect(mockPreview).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));

    expect(await screen.findByText('Show - S01E01.mkv')).toBeTruthy();
    expect(screen.getByText('ja')).toBeTruthy();
    expect(screen.getByText('fr')).toBeTruthy();
    expect(mockPreview).toHaveBeenCalledWith({ scope: 'all' }, 0);
  });

  it('keeps removal disabled while the setting is off', async () => {
    mockPreview.mockResolvedValue(page());
    renderPanel();
    const boxes = screen.getAllByRole('checkbox') as HTMLInputElement[];
    expect(boxes[1].disabled).toBe(true);
    expect(screen.getByText('repair.stream_sweep.remove_off_hint')).toBeTruthy();
  });

  it('runs a dry run directly and a real run only after confirming the numbers', async () => {
    mockPreview.mockResolvedValue(page());
    mockRun.mockResolvedValue({ total: 1 });
    renderPanel();
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    await screen.findByText('Show - S01E01.mkv');

    fireEvent.click(screen.getByText('repair.stream_sweep.dry_run'));
    await waitFor(() => expect(mockRun).toHaveBeenCalledTimes(1));
    expect(mockRun.mock.calls[0][1]).toMatchObject({ extract: true, remove: false, dry_run: true });

    fireEvent.click(screen.getByText('repair.stream_sweep.run'));
    expect(await screen.findByText(/"extract":2,"remove":0,"videos":1/)).toBeTruthy();
    expect(mockRun).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByText('repair.stream_sweep.confirm_button'));
    await waitFor(() => expect(mockRun).toHaveBeenCalledTimes(2));
    expect(mockRun.mock.calls[1][1]).toMatchObject({ dry_run: false });
  });

  it('shows the refusal when the backend says an action is switched off', async () => {
    mockPreview.mockResolvedValue(page());
    mockRun.mockRejectedValue({ response: { data: { code: 'extract_disabled' } } });
    renderPanel();
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    await screen.findByText('Show - S01E01.mkv');
    fireEvent.click(screen.getByText('repair.stream_sweep.dry_run'));
    expect(await screen.findByText('repair.stream_sweep.refused')).toBeTruthy();
  });
});
