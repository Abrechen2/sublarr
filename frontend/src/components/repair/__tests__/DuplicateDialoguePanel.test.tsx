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
  return {
    qc,
    ...render(
      <QueryClientProvider client={qc}>
        <DuplicateDialoguePanel language={language} />
      </QueryClientProvider>,
    ),
  };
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
    expect(screen.getByTestId('dup-lock-reason')).toBeTruthy()
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0)
  })

  it('says so when a group is only nearly the same', async () => {
    mockGet.mockResolvedValue(result([{ ...decidedGroup(), match: 'near', similarity: 0.953 }]));
    renderPanel();
    expect(await screen.findByText('repair.duplicate_dialogue.near:{"percent":95}')).toBeTruthy();
  });

  it('selects nothing on its own and takes suggestions only on request', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    renderPanel();
    await screen.findByText('S01E02');
    expect(requeueButton().textContent).toContain('"count":0');
    expect((requeueButton() as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('dup-take-page'));
    expect(requeueButton().textContent).toContain('"count":1');
  });

  it('keeps the selection across pages and says which scope a bulk button has', async () => {
    const groups = Array.from({ length: 30 }, (_, i) => decidedGroup(`Show${String(i).padStart(2, '0')}`));
    mockGet.mockResolvedValue(result(groups));
    renderPanel();
    await screen.findByText('Show00 - S01E02.de.ass');
    expect(screen.getByTestId('dup-take-page').textContent).toContain('"count":25');
    expect(screen.getByTestId('dup-take-all').textContent).toContain('"count":30');
    fireEvent.click(screen.getByTestId('dup-take-page'));
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.next'));
    await screen.findByText('Show29 - S01E02.de.ass');
    expect(requeueButton().textContent).toContain('"count":25'); // nothing dropped when paging
    expect(screen.getByTestId('dup-selected').textContent).toContain('"files":25,"groups":25');
    fireEvent.click(screen.getByTestId('dup-take-all'));
    expect(requeueButton().textContent).toContain('"count":30');
  });

  it('drops a selected file that a new scan no longer lists', async () => {
    mockGet.mockResolvedValue(result([decidedGroup('A'), decidedGroup('B')]));
    const view = renderPanel();
    await screen.findByText('A - S01E02.de.ass');
    fireEvent.click(screen.getByTestId('dup-take-all'));
    expect(requeueButton().textContent).toContain('"count":2');
    mockGet.mockResolvedValue(result([decidedGroup('B')]));
    await view.qc.invalidateQueries({ queryKey: ['repair-duplicate-dialogue'] });
    await waitFor(() => expect(requeueButton().textContent).toContain('"count":1'));
  });

  it('splits the groups into three disjoint tabs and never offers a checkbox in a locked one', async () => {
    const locked = { ...decidedGroup('Locked'), ambiguous: true };
    const video = { ...undecidedGroup, series: 'Video', duplicate_video: true };
    mockGet.mockResolvedValue(result([decidedGroup(), undecidedGroup, locked, video]));
    renderPanel();
    await screen.findByTestId('dup-tab-suggested');
    expect(screen.getByTestId('dup-tab-suggested').textContent).toContain('"count":1');
    expect(screen.getByTestId('dup-tab-manual').textContent).toContain('"count":1');
    expect(screen.getByTestId('dup-tab-locked').textContent).toContain('"count":2');
    fireEvent.click(screen.getByTestId('dup-tab-locked'));
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
    expect(screen.getAllByTestId('dup-lock-reason')).toHaveLength(2);
  });

  it('opens the first tab that has groups', async () => {
    mockGet.mockResolvedValue(result([undecidedGroup]));
    renderPanel();
    expect(await screen.findByTestId('dup-group-manual')).toBeTruthy();
  });

  it('never pre-selects in an undecided group', async () => {
    mockGet.mockResolvedValue(result([undecidedGroup]));
    renderPanel();
    await screen.findByText('Other - S01E04.de.ass');
    expect((requeueButton() as HTMLButtonElement).disabled).toBe(true);
  });

  async function pickDecided() {
    await screen.findByText('Show - S01E02.de.ass');
    fireEvent.click(screen.getByTestId('dup-take-page'));
  }

  it('asks for confirmation naming every selected file before anything is moved', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockResolvedValue({ requeued: 1 });
    renderPanel();
    await pickDecided();
    fireEvent.click(requeueButton());
    expect(await screen.findByText('repair.duplicate_dialogue.confirm_message:{"count":1}')).toBeTruthy();
    expect(screen.getByTestId('dup-confirm-list').textContent).toBe('Show - S01E02.de.ass');
    expect(mockRequeue).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.confirm_button'));
    await waitFor(() => expect(mockRequeue).toHaveBeenCalledWith(['/tv/Show/Show - S01E02.de.ass']));
    expect(await screen.findByText('repair.duplicate_dialogue.requeued:{"count":1}')).toBeTruthy();
  });

  it('does not claim success when nothing was requeued', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockResolvedValue({ requeued: 0 });
    renderPanel();
    await pickDecided();
    fireEvent.click(requeueButton());
    fireEvent.click(await screen.findByText('repair.duplicate_dialogue.confirm_button'));
    expect(await screen.findByText('repair.duplicate_dialogue.requeued_none')).toBeTruthy();
    expect(screen.queryByText(/repair\.duplicate_dialogue\.requeued:/)).toBeNull();
  });

  it('reports a failed requeue', async () => {
    mockGet.mockResolvedValue(result([decidedGroup()]));
    mockRequeue.mockRejectedValue(new Error('boom'));
    renderPanel();
    await pickDecided();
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

  describe('issue #89 follow-up', () => {
    const swapped = (g: ReturnType<typeof decidedGroup>) => ({
      ...g,
      members: g.members.map((m) => ({ ...m, flagged: !m.flagged, likely_owner: !m.flagged })),
    });

    it('discards the selection and closes the confirmation when a new scan result arrives', async () => {
      mockGet.mockResolvedValue(result([decidedGroup('A'), decidedGroup('B')]));
      const view = renderPanel();
      await screen.findByText('A - S01E02.de.ass');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      fireEvent.click(requeueButton());
      expect(await screen.findByTestId('dup-confirm-list')).toBeTruthy();

      mockGet.mockResolvedValue(
        result([swapped(decidedGroup('A')), swapped(decidedGroup('B'))], { finished_at: '2026-12-14T11:00:00+00:00' }),
      );
      await view.qc.invalidateQueries({ queryKey: ['repair-duplicate-dialogue'] });
      await waitFor(() => expect(screen.queryByTestId('dup-confirm-list')).toBeNull());
      expect(requeueButton().textContent).toContain('"count":0');
    });

    it('keeps the selection when the same result is fetched again', async () => {
      mockGet.mockResolvedValue(result([decidedGroup('A')]));
      const view = renderPanel();
      await screen.findByText('A - S01E02.de.ass');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      await view.qc.invalidateQueries({ queryKey: ['repair-duplicate-dialogue'] });
      await waitFor(() => expect(mockGet).toHaveBeenCalledTimes(2));
      expect(requeueButton().textContent).toContain('"count":1');
    });

    it('closes an open confirmation as soon as a scan runs, also one started elsewhere', async () => {
      mockGet.mockResolvedValue(result([decidedGroup('A')]));
      const view = renderPanel();
      await screen.findByText('A - S01E02.de.ass');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      fireEvent.click(requeueButton());
      await screen.findByTestId('dup-confirm-list');
      mockGet.mockResolvedValue(result([decidedGroup('A')], { job: { ...idleJob, running: true, total: 10 } }));
      await view.qc.invalidateQueries({ queryKey: ['repair-duplicate-dialogue'] });
      await waitFor(() => expect(screen.queryByTestId('dup-confirm-list')).toBeNull());
    });

    const mixed = () => [
      decidedGroup('De'),
      { ...decidedGroup('En'), language: 'en' },
      { ...decidedGroup('Vi'), language: 'vi' },
    ];

    it('names the language of the result, apart from the field for the next scan', async () => {
      mockGet.mockResolvedValue(result(mixed(), { params: { language: null } }));
      renderPanel('de');
      expect((await screen.findByTestId('dup-scope')).textContent).toContain('repair.duplicate_dialogue.scope_all');
    });

    it('takes only suggestions of the wanted language and says why', async () => {
      mockGet.mockResolvedValue(result(mixed(), { params: { language: null } }));
      renderPanel('de');
      await screen.findByTestId('dup-take-all');
      expect(screen.getByTestId('dup-take-all').textContent).toContain('"count":1');
      expect(screen.getByTestId('dup-scope-mismatch')).toBeTruthy();
    });

    it('takes every language when the field is empty', async () => {
      mockGet.mockResolvedValue(result(mixed(), { params: { language: null } }));
      renderPanel('');
      await screen.findByTestId('dup-take-all');
      expect(screen.getByTestId('dup-take-all').textContent).toContain('"count":3');
    });

    it('drops selected files of another language when the filter changes', async () => {
      mockGet.mockResolvedValue(result(mixed(), { params: { language: null } }));
      const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const tree = (lang: string) => (
        <QueryClientProvider client={qc}>
          <DuplicateDialoguePanel language={lang} />
        </QueryClientProvider>
      );
      const view = render(tree(''));
      await screen.findByTestId('dup-take-all');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      expect(requeueButton().textContent).toContain('"count":3');
      view.rerender(tree('de'));
      await waitFor(() => expect(requeueButton().textContent).toContain('"count":1'));
    });

    it('breaks the confirmation down by language', async () => {
      mockGet.mockResolvedValue(result(mixed(), { params: { language: null } }));
      renderPanel('');
      await screen.findByTestId('dup-take-all');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      fireEvent.click(requeueButton());
      const list = await screen.findByTestId('dup-confirm-languages');
      expect(list.textContent).toContain('de');
      expect(list.textContent).toContain('en');
      expect(list.textContent).toContain('vi');
    });

    it('sends exactly one request however often the confirm button is pressed', async () => {
      mockGet.mockResolvedValue(result([decidedGroup('A')]));
      let release: (v: { requeued: number }) => void = () => {};
      mockRequeue.mockReturnValue(new Promise((r) => { release = r; }));
      renderPanel();
      await screen.findByText('A - S01E02.de.ass');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      fireEvent.click(requeueButton());
      const confirm = await screen.findByText('repair.duplicate_dialogue.confirm_button');
      fireEvent.click(confirm);
      fireEvent.click(confirm);
      fireEvent.keyDown(confirm, { key: 'Enter' });
      await waitFor(() => expect(mockRequeue).toHaveBeenCalledTimes(1));
      await new Promise((r) => setTimeout(r, 50));
      expect(mockRequeue).toHaveBeenCalledTimes(1);
      release({ requeued: 1 });
    });

    it('lets the user retry after a failed request', async () => {
      mockGet.mockResolvedValue(result([decidedGroup('A')]));
      mockRequeue.mockRejectedValueOnce(new Error('boom')).mockResolvedValue({ requeued: 1 });
      renderPanel();
      await screen.findByText('A - S01E02.de.ass');
      fireEvent.click(screen.getByTestId('dup-take-all'));
      fireEvent.click(requeueButton());
      fireEvent.click(await screen.findByText('repair.duplicate_dialogue.confirm_button'));
      await screen.findByText('repair.duplicate_dialogue.requeue_failed');
      fireEvent.click(requeueButton());
      fireEvent.click(await screen.findByText('repair.duplicate_dialogue.confirm_button'));
      await waitFor(() => expect(mockRequeue).toHaveBeenCalledTimes(2));
    });
  });
});
