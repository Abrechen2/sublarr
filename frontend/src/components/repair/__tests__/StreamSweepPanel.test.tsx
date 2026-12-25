import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { StreamSweepPanel } from '../StreamSweepPanel';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => {
      if (!o) return k;
      // reason codes fall back to the raw code, like i18next does for a missing key
      if ('defaultValue' in o) return k.startsWith('repair.stream_sweep.reason.') ? `${k}|${o.detail}` : String(o.defaultValue);
      return `${k}:${JSON.stringify(o)}`;
    },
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
  remaining: 0, planned: { extract: 0, extract_remove: 0, remove: 0, keep: 0, skip: 0 }, recent: [],
  allow_extract: true, allow_remove: false, keep_languages: ['de', 'en', 'ja'],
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

  it('says which languages are kept and that everything else is removed', async () => {
    renderPanel();
    await waitFor(() =>
      expect(screen.getByTestId('sweep-keep-note').textContent).toContain('DE, EN, JA'),
    );
    expect(screen.getByTestId('sweep-keep-note').textContent).toContain('repair.stream_sweep.keep_note');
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

  // --- review 5 #3 / #13 ---

  it('always asks the backend to resume behind the last run', async () => {
    mockPreview.mockResolvedValue(page());
    mockRun.mockResolvedValue({ total: 1, remaining: 0 });
    renderPanel();
    fireEvent.click(screen.getByText('repair.stream_sweep.dry_run'));
    await waitFor(() => expect(mockRun).toHaveBeenCalledTimes(1));
    expect(mockRun.mock.calls[0][1]).toMatchObject({ resume: true, limit: 500 });
  });

  it('says how many videos are left after a run that stopped at its limit', async () => {
    mockStatus.mockResolvedValue({ ...idleStatus, dry_run: false, total: 500, done: 500, remaining: 1234 });
    renderPanel();
    expect(await screen.findByText('repair.stream_sweep.remaining:{"count":1234}')).toBeTruthy();
  });

  it('shows the plan of a finished dry run', async () => {
    mockStatus.mockResolvedValue({
      ...idleStatus, total: 1, done: 1,
      planned: { extract: 1, extract_remove: 1, remove: 0, keep: 0, skip: 0 },
      recent: [{ file: '/tv/Show/Show - S01E02.mkv', status: 'dry_run', detail: '', tracks: page().videos[0].tracks }],
    });
    renderPanel();
    expect(await screen.findByText('repair.stream_sweep.dry_run_plan')).toBeTruthy();
    expect(screen.getByText('Show - S01E02.mkv')).toBeTruthy();
    expect(screen.getByText('ja')).toBeTruthy();
  });

  it('reports a failed preview', async () => {
    mockPreview.mockRejectedValue(new Error('boom'));
    renderPanel();
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText('repair.stream_sweep.preview_failed')).toBeTruthy();
  });

  it('drops the preview when the series id changes', async () => {
    mockPreview.mockResolvedValue(page());
    renderPanel();
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'series' } });
    fireEvent.change(screen.getByPlaceholderText('repair.stream_sweep.series_id'), { target: { value: '5' } });
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    await screen.findByText('Show - S01E01.mkv');
    fireEvent.change(screen.getByPlaceholderText('repair.stream_sweep.series_id'), { target: { value: '6' } });
    expect(screen.queryByText('Show - S01E01.mkv')).toBeNull();
  });

  it('drops the preview when the path changes', async () => {
    mockPreview.mockResolvedValue(page());
    renderPanel();
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'video' } });
    fireEvent.change(screen.getByPlaceholderText('repair.stream_sweep.path'), { target: { value: '/tv/a.mkv' } });
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    await screen.findByText('Show - S01E01.mkv');
    fireEvent.change(screen.getByPlaceholderText('repair.stream_sweep.path'), { target: { value: '/tv/b.mkv' } });
    expect(screen.queryByText('Show - S01E01.mkv')).toBeNull();
  });

  it('translates reason codes, part by part', async () => {
    mockPreview.mockResolvedValue(page());
    renderPanel();
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    expect(
      await screen.findByText(
        'repair.stream_sweep.reason.unwanted_language| · repair.stream_sweep.reason.extract_first|',
      ),
    ).toBeTruthy();
  });

  it('ignores a late video preview after switching to the whole library', async () => {
    let finish!: (data: ReturnType<typeof page>) => void;
    mockPreview.mockReturnValueOnce(new Promise((resolve) => { finish = resolve }));
    renderPanel();
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'video' } });
    fireEvent.change(screen.getByPlaceholderText('repair.stream_sweep.path'), { target: { value: '/tv/single.mkv' } });
    fireEvent.click(screen.getByText('repair.stream_sweep.preview'));
    await waitFor(() => expect(mockPreview).toHaveBeenCalledTimes(1));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'all' } });
    await act(async () => finish(page()));
    expect(screen.queryByText('Show - S01E01.mkv')).toBeNull();
    expect(screen.getByText('repair.stream_sweep.run')).toBeDisabled();
  });
});
