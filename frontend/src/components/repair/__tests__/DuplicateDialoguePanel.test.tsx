import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { DuplicateDialoguePanel } from '../DuplicateDialoguePanel';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: { count?: number }) => (o?.count !== undefined ? `${k}:${o.count}` : k),
  }),
}));

const mockScan = vi.fn();
const mockRequeue = vi.fn();
vi.mock('@/api/system/repair', () => ({
  scanDuplicateDialogue: (language?: string) => mockScan(language),
  requeueDuplicateDialogue: (paths: string[]) => mockRequeue(paths),
}));

const member = (n: number, over = {}) => ({
  video: `/tv/Show/Show - S01E0${n}.mkv`,
  sidecar: `/tv/Show/Show - S01E0${n}.de.ass`,
  episode: `S01E0${n}`,
  modified_at: 1,
  size_bytes: 10,
  provenance: 'unknown',
  release: '',
  flagged: false,
  ...over,
});

const decided = {
  series: 'Show',
  language: 'de',
  format: 'ass',
  dialogue_lines: 416,
  undecided: false,
  members: [member(1, { provenance: 'match' }), member(2, { provenance: 'mismatch', flagged: true })],
};
const undecided = {
  ...decided,
  series: 'Other',
  undecided: true,
  members: [member(3), member(4, { flagged: true })],
};

function renderPanel(language = 'de') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <DuplicateDialoguePanel language={language} />
    </QueryClientProvider>,
  );
}

describe('DuplicateDialoguePanel', () => {
  beforeEach(() => {
    mockScan.mockReset();
    mockRequeue.mockReset();
  });

  it('scans only on demand and lists every member of a group', async () => {
    mockScan.mockResolvedValue({ count: 1, groups: [decided], files_read: 2, capped: false });
    renderPanel();
    expect(mockScan).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.scan'));
    expect(await screen.findByText('Show - S01E01.de.ass')).toBeTruthy();
    expect(screen.getByText('Show - S01E02.de.ass')).toBeTruthy();
    expect(mockScan).toHaveBeenCalledWith('de');
  });

  it('pre-selects the flagged member of a decided group only and sends the picked paths', async () => {
    mockScan.mockResolvedValue({
      count: 2,
      groups: [decided, undecided],
      files_read: 4,
      capped: false,
    });
    mockRequeue.mockResolvedValue({ requeued: 1 });
    renderPanel();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.scan'));
    await screen.findByText('Show - S01E02.de.ass');
    expect(screen.getAllByText('repair.duplicate_dialogue.undecided')).toHaveLength(1);

    fireEvent.click(screen.getByText('repair.duplicate_dialogue.requeue:1'));
    await waitFor(() =>
      expect(mockRequeue).toHaveBeenCalledWith(['/tv/Show/Show - S01E02.de.ass']),
    );
  });

  it('lets the user pick a member of an undecided group', async () => {
    mockScan.mockResolvedValue({ count: 1, groups: [undecided], files_read: 2, capped: false });
    mockRequeue.mockResolvedValue({ requeued: 1 });
    renderPanel();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.scan'));
    await screen.findByText('Show - S01E03.de.ass');
    expect(
      (screen.getByText('repair.duplicate_dialogue.requeue:0').closest('button') as HTMLButtonElement)
        .disabled,
    ).toBe(true);

    fireEvent.click(screen.getByLabelText('Show - S01E03.de.ass'));
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.requeue:1'));
    await waitFor(() =>
      expect(mockRequeue).toHaveBeenCalledWith(['/tv/Show/Show - S01E03.de.ass']),
    );
  });

  it('says when the pass stopped at its cap and when nothing was found', async () => {
    mockScan.mockResolvedValue({ count: 0, groups: [], files_read: 4000, capped: true });
    renderPanel();
    fireEvent.click(screen.getByText('repair.duplicate_dialogue.scan'));
    expect(await screen.findByText('repair.duplicate_dialogue.none')).toBeTruthy();
    expect(screen.getByText('repair.duplicate_dialogue.capped')).toBeTruthy();
  });
});
