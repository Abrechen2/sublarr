import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DuplicateDialoguePanel } from '../DuplicateDialoguePanel';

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
  getDuplicateDialogue: () => mockGet(),
  runDuplicateDialogue: (language?: string) => mockRun(language),
  cancelDuplicateDialogue: () => mockCancel(),
  requeueDuplicateDialogue: (paths: string[]) => mockRequeue(paths),
}));

const member = (series: string, n: number, over = {}) => ({
  video: `/tv/${series}/${series} - S01E${String(n).padStart(2, '0')}.mkv`,
  sidecar: `/tv/${series}/${series} - S01E${String(n).padStart(2, '0')}.de.ass`,
  episode: `S01E${String(n).padStart(2, '0')}`,
  modified_at: 1,
  size_bytes: 10,
  provenance: 'unknown',
  release: '',
  flagged: false,
  embedded_lift: null,
  likely_owner: false,
  ...over,
});

const decidedGroup = (series = 'Show') => ({
  series,
  language: 'de',
  format: 'ass',
  dialogue_lines: 416,
  undecided: false,
  match: 'exact',
  similarity: 1,
  members: [
    member(series, 1, { provenance: 'match' }),
    member(series, 2, { provenance: 'mismatch', flagged: true }),
  ],
});
const undecidedGroup = {
  ...decidedGroup('Other'),
  undecided: true,
  members: [member('Other', 3, { likely_owner: true, embedded_lift: 0.8 }), member('Other', 4, { flagged: true, embedded_lift: 0.01 })],
};

const idleJob = {
  running: false, done: 0, total: 0, files_read: 0, cancel_requested: false,
  started_at: null, finished_at: null, error: '',
};

function result(groups: unknown[], over: Record<string, unknown> = {}) {
  return {
    count: groups.length, groups, files_read: 2, capped: false, cancelled: false,
    scanned: true, finished_at: '2026-12-04T10:00:00+00:00', params: {}, job: idleJob, ...over,
  };
}

function renderPanel(language = 'de') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DuplicateDialoguePanel language={language} />
    </QueryClientProvider>,
  );
}

const requeueButton = () => screen.getByRole('button', { name: /repair\.duplicate_dialogue\.requeue:/ });

describe('DuplicateDialoguePanel', () => {
  beforeEach(() => {
    mockGet.mockReset();
    mockRun.mockReset().mockResolvedValue(undefined);
    mockCancel.mockReset().mockResolvedValue(undefined);
    mockRequeue.mockReset();
  });

  it('shows the last result without scanning and starts a pass only on demand', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    renderPanel();
    expect(await screen.findByText('Show - S01E01.de.ass')).toBeTruthy();
    expect(screen.getByText('Show - S01E02.de.ass')).toBeTruthy();
    expect(mockRun).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.scan'));
    await waitFor(() => expect(mockRun).toHaveBeenCalledWith('de'));
  });

  it('shows the progress of a running pass and can stop it', async () => {
    mockGet.mockResolvedValue(
      result([], { scanned: false, job: { ...idleJob, running: true, done: 40, total: 4000, files_read: 37 } }),
    );
    renderPanel();
    expect(
      await screen.findByText('repair.duplicate_dialogue.progress:{"done":40,"total":4000,"files":37}'),
    ).toBeTruthy();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.stop'));
    await waitFor(() => expect(mockCancel).toHaveBeenCalled());
  });

  it('labels every member with its episode and marks the likely owner', async () => {
    mockGet.mockResolvedValue(result([undecidedGroup]));
    renderPanel();
    expect(await screen.findByText('S01E03')).toBeTruthy();
    expect(screen.getByText('S01E04')).toBeTruthy();
    expect(screen.getAllByText('repair.duplicate_dialogue.likely_owner')).toHaveLength(1);
    expect(screen.getByText('repair.duplicate_dialogue.undecided')).toBeTruthy();
  });

  it('lists what each witness said about a member', async () => {
    const group = {
      ...undecidedGroup,
      members: [
        member('Other', 3, {
          likely_owner: true,
          evidence: [{ kind: 'sibling', verdict: 'fits', detail: 'lift 0.6' }],
        }),
        member('Other', 4, {
          flagged: true,
          evidence: [
            { kind: 'sibling', verdict: 'foreign', detail: 'lift 0.01' },
            { kind: 'runtime', verdict: 'foreign', detail: 'dialogue until 1500 s' },
          ],
        }),
      ],
    }
    mockGet.mockResolvedValue(result([group]))
    renderPanel()
    const lines = (await screen.findAllByTestId('dup-evidence')).map((el) => el.textContent)
    expect(lines).toEqual([
      'repair.duplicate_dialogue.evidence_sibling: repair.duplicate_dialogue.evidence_fits',
      'repair.duplicate_dialogue.evidence_sibling: repair.duplicate_dialogue.evidence_foreign · repair.duplicate_dialogue.evidence_runtime: repair.duplicate_dialogue.evidence_foreign',
    ])
  })

  it('shows a duplicate video without checkboxes and says it is not a subtitle error', async () => {
    const group = { ...undecidedGroup, duplicate_video: true, members: [member('Other', 3), member('Other', 4)] }
    mockGet.mockResolvedValue(result([group]))
    renderPanel()
    expect(await screen.findByTestId('dup-video-badge')).toBeTruthy()
    expect(screen.getByTestId('dup-video-note')).toBeTruthy()
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
  })

  it('says so when a group is only nearly the same', async () => {
    mockGet.mockResolvedValue(result([{ ...decidedGroup(), match: 'near', similarity: 0.953 }]));
    renderPanel();
    expect(await screen.findByText('repair.duplicate_dialogue.near:{"percent":95}')).toBeTruthy();
  });

  it('pre-selects the flagged files of decided groups on the shown page only', async () => {
    const groups = Array.from({ length: 30 }, (_, i) => decidedGroup(`Show${String(i).padStart(2, '0')}`));
    mockGet.mockResolvedValue(result(groups));
    mockRequeue.mockResolvedValue({ requeued: 25 });
    renderPanel();
    await screen.findByText('Show00 - S01E02.de.ass');
    // 30 groups are flagged, 25 are on the page: 25 are selected, not 30
    expect(requeueButton().textContent).toContain('"count":25');
    expect(screen.queryByText('Show29 - S01E02.de.ass')).toBeNull();

    fireEvent.click(screen.getByText('repair.duplicate_dialogue.next'));
    expect(await screen.findByText('Show29 - S01E02.de.ass')).toBeTruthy();
    expect(requeueButton().textContent).toContain('"count":5');
  });

  it('never pre-selects in an undecided group', async () => {
    mockGet.mockResolvedValue(result([undecidedGroup]));
    renderPanel();
    await screen.findByText('Other - S01E04.de.ass');
    expect((requeueButton() as HTMLButtonElement).disabled).toBe(true);
  });

  it('asks for confirmation with the number before anything is moved', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockResolvedValue({ requeued: 1 });
    renderPanel();
    await screen.findByText('Show - S01E02.de.ass');
    fireEvent.click(requeueButton());
    expect(await screen.findByText('repair.duplicate_dialogue.confirm_message:{"count":1}')).toBeTruthy();
    expect(mockRequeue).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.confirm_button'));
    await waitFor(() => expect(mockRequeue).toHaveBeenCalledWith(['/tv/Show/Show - S01E02.de.ass']));
    expect(await screen.findByText('repair.duplicate_dialogue.requeued:{"count":1}')).toBeTruthy();
  });

  it('does not claim success when nothing was requeued', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockResolvedValue({ requeued: 0 });
    renderPanel();
    await screen.findByText('Show - S01E02.de.ass');
    fireEvent.click(requeueButton());
    fireEvent.click(await screen.findByText('repair.duplicate_dialogue.confirm_button'));
    expect(await screen.findByText('repair.duplicate_dialogue.requeued_none')).toBeTruthy();
    expect(screen.queryByText(/repair\.duplicate_dialogue\.requeued:/)).toBeNull();
  });

  it('reports a failed requeue', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockRejectedValue(new Error('boom'));
    renderPanel();
    await screen.findByText('Show - S01E02.de.ass');
    fireEvent.click(requeueButton());
    fireEvent.click(await screen.findByText('repair.duplicate_dialogue.confirm_button'));
    expect(await screen.findByText('repair.duplicate_dialogue.requeue_failed')).toBeTruthy();
  });

  it('reports when the result cannot be loaded or the pass failed', async () => {
    mockGet.mockRejectedValue(new Error('down'));
    renderPanel();
    expect(await screen.findByText('repair.duplicate_dialogue.load_failed')).toBeTruthy();
  });

  it('shows the error of a failed pass', async () => {
    mockGet.mockResolvedValue(result([], { job: { ...idleJob, error: 'boom' } }));
    renderPanel();
    expect(await screen.findByText('repair.duplicate_dialogue.scan_failed:{"error":"boom"}')).toBeTruthy();
  });
});
