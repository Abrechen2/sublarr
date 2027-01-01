import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { LanguageAgreementPanel } from '../LanguageAgreementPanel';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o ? `${k}:${JSON.stringify(o)}` : k),
  }),
}));

const mockGet = vi.fn();
const mockRun = vi.fn();
const mockCancel = vi.fn();
const mockRequeue = vi.fn();
vi.mock('@/api/system/repair', () => ({
  getLanguageAgreement: () => mockGet(),
  runLanguageAgreement: (language?: string) => mockRun(language),
  cancelLanguageAgreement: () => mockCancel(),
  requeueLanguageAgreement: (items: unknown[]) => mockRequeue(items),
}));

const finding = (n: number, over: Record<string, unknown> = {}) => {
  const base = `/tv/Show/Show - S01E${String(n).padStart(2, '0')}`;
  return {
    video: `${base}.mkv`,
    kind: 'wrong_episode_or_content',
    culprit: `${base}.de.ass`,
    evidence: ['embedded_disagrees'],
    language_a: 'de',
    language_b: 'en',
    sidecar_a: `${base}.de.ass`,
    sidecar_b: '',
    source_b: 'embedded',
    stream_b: 0,
    share: 0.32,
    baseline: 0.3,
    lift: 0.02,
    offset_s: null,
    lines_a: 416,
    lines_b: 402,
    text_check: null,
    twin_of: '',
    synopsis: null,
    duration_s: 1420,
    culprit_mtime_ns: 1700000000000000000,
    culprit_size: 4096,
    culprit_sha256: 'a'.repeat(64),
    ...over,
  };
};

const idleJob = {
  running: false, done: 0, total: 0, files_read: 0, cancel_requested: false,
  started_at: null, finished_at: null, error: '',
};

function result(findings: unknown[], over: Record<string, unknown> = {}) {
  return {
    count: findings.length, findings, unclear: 0, pending: 0, videos: 100, cancelled: false,
    scanned: true, finished_at: '2026-12-04T10:00:00+00:00', params: {}, job: idleJob, ...over,
  };
}

function renderPanel(language = 'de') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <LanguageAgreementPanel language={language} />
    </QueryClientProvider>,
  );
}

const requeueButton = () =>
  screen.getByRole('button', { name: /repair\.language_agreement\.requeue:/ });

describe('LanguageAgreementPanel', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockRun.mockReset().mockResolvedValue(undefined);
    mockCancel.mockReset().mockResolvedValue(undefined);
    mockRequeue.mockReset();
  });

  it('shows the last result without scanning and starts a pass only on demand', async () => {
    mockGet.mockResolvedValue(result([finding(1)]));
    renderPanel();
    expect(await screen.findByText('Show - S01E01.de.ass')).toBeTruthy();
    expect(mockRun).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('repair.language_agreement.scan'));
    await waitFor(() => expect(mockRun).toHaveBeenCalledWith('de'));
  });

  it('names the culprit, what kind of fault it is and the evidence', async () => {
    mockGet.mockResolvedValue(
      result([
        finding(1),
        finding(2, {
          kind: 'misaligned', offset_s: 6.1, evidence: ['sidecar_offset', 'cues_past_video_end'],
          source_b: 'sidecar', sidecar_b: '/tv/Show/Show - S01E02.en.srt',
        }),
      ]),
    );
    renderPanel();
    expect(await screen.findByText('repair.language_agreement.kind_wrong_episode_or_content')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.kind_misaligned:{"seconds":"6.1"}')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.evidence.embedded_disagrees')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.evidence.sidecar_offset')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.evidence.cues_past_video_end')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.sync_hint')).toBeTruthy();
  });

  it('names the episode whose synopsis a lone sidecar reads like', async () => {
    mockGet.mockResolvedValue(
      result([
        finding(5, {
          evidence: ['synopsis_names_other_episode'],
          language_a: 'en', language_b: 'en', culprit: '/tv/Show/Show - S01E05.en.srt',
          sidecar_a: '/tv/Show/Show - S01E05.en.srt', sidecar_b: '', source_b: 'sidecar',
          stream_b: null, synopsis: { season: 1, episode: 6, own: 0.4, other: 3.25 },
        }),
      ]),
    );
    renderPanel('en');
    expect(await screen.findByText('Show - S01E05.en.srt')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.evidence.synopsis_names_other_episode')).toBeTruthy();
    expect(
      screen.getByText(
        'repair.language_agreement.against_synopsis:{"episode":"S01E06","other":"3.25","own":"0.40"}',
      ),
    ).toBeTruthy();
    expect(screen.queryByText(/against_sidecar/)).toBeNull();
  });

  it('selects nothing by itself and asks before anything moves', async () => {
    mockGet.mockResolvedValue(result([finding(1), finding(2)]));
    mockRequeue.mockResolvedValue({ requeued: 1 });
    renderPanel();
    await screen.findByText('Show - S01E01.de.ass');
    expect(requeueButton().textContent).toContain('"count":0');
    expect((requeueButton() as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('Show - S01E02.de.ass'));
    fireEvent.click(requeueButton());
    expect(mockRequeue).not.toHaveBeenCalled();
    expect(screen.getByText('repair.language_agreement.confirm_message:{"count":1}')).toBeTruthy();
    fireEvent.click(screen.getByText('repair.language_agreement.confirm_button'));
    await waitFor(() =>
      expect(mockRequeue).toHaveBeenCalledWith([
        {
          video: '/tv/Show/Show - S01E02.mkv',
          language: 'de',
          path: '/tv/Show/Show - S01E02.de.ass',
          mtime_ns: 1700000000000000000,
          size: 4096,
          sha256: 'a'.repeat(64),
        },
      ]),
    );
    expect(await screen.findByText('repair.language_agreement.requeued:{"count":1}')).toBeTruthy();
  });

  it('says so when nothing was moved', async () => {
    mockGet.mockResolvedValue(result([finding(1)]));
    mockRequeue.mockResolvedValue({ requeued: 0 });
    renderPanel();
    fireEvent.click(await screen.findByLabelText('Show - S01E01.de.ass'));
    fireEvent.click(requeueButton());
    fireEvent.click(screen.getByText('repair.language_agreement.confirm_button'));
    expect(await screen.findByText('repair.language_agreement.requeued_none')).toBeTruthy();
    expect(mockRun).not.toHaveBeenCalled();
  });

  it('keeps the unclear and the unread videos apart from the findings', async () => {
    mockGet.mockResolvedValue(result([], { unclear: 267, pending: 1200 }));
    renderPanel();
    expect(await screen.findByText('repair.language_agreement.none')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.unclear:{"count":267}')).toBeTruthy();
    expect(screen.getByText('repair.language_agreement.pending:{"count":1200}')).toBeTruthy();
    expect((requeueButton() as HTMLButtonElement).disabled).toBe(true);
  });

  it('shows the progress of a running pass and can stop it', async () => {
    mockGet.mockResolvedValue(
      result([], { scanned: false, job: { ...idleJob, running: true, done: 40, total: 4000 } }),
    );
    renderPanel();
    expect(
      await screen.findByText('repair.language_agreement.progress:{"done":40,"total":4000}'),
    ).toBeTruthy();
    fireEvent.click(screen.getByText('repair.language_agreement.stop'));
    await waitFor(() => expect(mockCancel).toHaveBeenCalled());
  });

  it('pages a long list and selects on the shown page only', async () => {
    mockGet.mockResolvedValue(result(Array.from({ length: 30 }, (_, i) => finding(i + 1))));
    renderPanel();
    fireEvent.click(await screen.findByLabelText('Show - S01E01.de.ass'));
    expect(requeueButton().textContent).toContain('"count":1');
    expect(screen.queryByText('Show - S01E26.de.ass')).toBeNull();
    fireEvent.click(screen.getByText('repair.language_agreement.next'));
    expect(await screen.findByText('Show - S01E26.de.ass')).toBeTruthy();
    expect(requeueButton().textContent).toContain('"count":0');
  });

  it('reports a failed pass', async () => {
    mockGet.mockResolvedValue(result([], { job: { ...idleJob, error: 'boom' } }));
    renderPanel();
    expect(await screen.findByText('repair.language_agreement.scan_failed:{"error":"boom"}')).toBeTruthy();
  });

  it('reports a failed stop while the pass is still running', async () => {
    mockGet.mockResolvedValue(result([], { job: { ...idleJob, running: true } }));
    mockCancel.mockRejectedValue(new Error('offline'));
    renderPanel();
    fireEvent.click(await screen.findByText('repair.language_agreement.stop'));
    expect(await screen.findByRole('alert')).toHaveTextContent('repair.stop_failed');
  });
});
