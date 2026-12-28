import { it, expect, vi, beforeEach } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, fireEvent } from '@testing-library/react';
import { api } from '@/api/core';
import { TimingAssistant } from './TimingAssistant';
import type { Track } from './workspace';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/api/core', () => ({ api: { post: vi.fn(), get: vi.fn() } }));
const edit = vi.fn();
const move = vi.fn();
const cues = Array.from({ length: 6 }, (_, i) => ({
  start: 2000 * i + 1000,
  end: 2000 * i + 2000,
  text: 'Subtitle ' + i,
  locked: i === 2,
}));
const track: Track = {
  id: '1',
  doc: { cues, newline: '\n' },
  role: 'dialog',
  format: 'srt',
  lang: 'de',
  index: 0,
};
const result = {
  source: 'embedded',
  match: 96,
  kind: 'offset',
  rows: cues.map(c => [c.start + 800, c.end + 800]),
  samples: [{ index: 0 }, { index: 5 }],
  cuts: [],
};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.get).mockResolvedValue({ data: { speech: [] } });
});
function setup(initial = track) {
  const q = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  function panel(t: Track) {
    return (
      <QueryClientProvider client={q}>
        <TimingAssistant
          video="/show.mkv"
          audio={1}
          label="German"
          language="de"
          track={t}
          edit={edit}
          move={move}
          pause={() => {}}
        />
      </QueryClientProvider>
    );
  }
  const view = render(panel(initial));
  fireEvent.click(screen.getByText('studio.timingCheck'));
  return (t: Track) => view.rerender(panel(t));
}
it('reviews before applying, skips locked cues and sends no text', async () => {
  vi.mocked(api.post).mockResolvedValue({ data: result });
  setup();
  const apply = await screen.findByText('studio.timingApply');
  expect(edit).not.toHaveBeenCalled();
  expect(api.post).toHaveBeenCalledWith(
    '/studio/timing',
    expect.objectContaining({ audio: 1 }),
    expect.anything()
  );
  expect(JSON.stringify(vi.mocked(api.post).mock.calls)).not.toContain('Subtitle');
  fireEvent.click(apply);
  expect(edit.mock.calls[0][0][0]).toMatchObject({ text: cues[0].text, start: 1800 });
  expect(edit.mock.calls[0][0][2]).toBe(cues[2]);
});
it('does not apply stale findings after an edit', async () => {
  vi.mocked(api.post).mockResolvedValue({ data: result });
  const update = setup();
  await screen.findByText('studio.timingApply');
  update({ ...track, doc: { ...track.doc, cues: [...cues] } });
  expect(screen.queryByText('studio.timingApply')).toBeNull();
});
it('does not apply a global estimate when timing is uncertain', async () => {
  vi.mocked(api.post).mockResolvedValue({
    data: { source: 'audio', kind: 'uncertain', rows: [], hint_ms: 1000 },
  });
  setup();
  await screen.findByText('studio.timing_uncertain');
  expect(screen.queryByText('studio.timingApply')).toBeNull();
});
it('protects a locked line when moving neighbours would cover it', async () => {
  vi.mocked(api.post).mockResolvedValue({
    data: { ...result, rows: cues.map(c => [c.start + 1800, c.end + 1800]) },
  });
  setup();
  await screen.findByText('studio.timingLocked');
  expect(screen.queryByText('studio.timingApply')).toBeNull();
});
it('keeps speech checks available for inconclusive tracks', async () => {
  vi.mocked(api.post).mockResolvedValue({ data: { source: 'audio', kind: 'uncertain', rows: [] } });
  setup();
  await screen.findByText('studio.timingWhisper');
  expect(screen.queryByText('studio.timingApply')).toBeNull();
});
it('reports occupied capacity separately and allows retrying', async () => {
  vi.mocked(api.post)
    .mockRejectedValueOnce({ isAxiosError: true, response: { status: 429 } })
    .mockResolvedValueOnce({ data: result });
  setup();
  expect(await screen.findByRole('alert')).toHaveTextContent('studio.speechBusy');
  fireEvent.click(screen.getByText('studio.timingCheck'));
  await screen.findByText('studio.timingApply');
  expect(screen.queryByRole('alert')).toBeNull();
});

it('identifies zero and negative durations before either check and opens the original line', async () => {
  vi.mocked(api.post).mockResolvedValue({ data: result });
  const rows = [...cues];
  rows[2] = { ...rows[2], end: rows[2].start };
  rows[5] = { ...rows[5], end: rows[5].start - 1, text: '{\\an8}Sign' };
  const update = setup({ ...track, doc: { ...track.doc, cues: rows } });
  expect(screen.getByRole('alert')).toHaveTextContent('studio.timingDuration');
  expect(screen.getByText('studio.timingCheck')).toBeDisabled();
  expect(screen.getByText(/studio.audioMatch/)).toBeDisabled();
  expect(screen.getByText(/#3$/)).toBeVisible();
  fireEvent.click(screen.getByText(/#6$/));
  expect(move).toHaveBeenCalledWith(5);
  expect(api.post).not.toHaveBeenCalled();
  expect(edit).not.toHaveBeenCalled();
  expect(rows[2].end).toBe(rows[2].start);
  expect(rows[5].end).toBe(rows[5].start - 1);
  update(track);
  expect(screen.queryByRole('alert')).toBeNull();
  fireEvent.click(screen.getByText(/studio.audioMatch/));
  await screen.findByText('studio.timingApply');
  expect(api.post).toHaveBeenCalledWith(
    '/studio/timing',
    expect.objectContaining({ mode: 'audio', rows: cues.map(c => [c.start, c.end]) }),
    expect.anything()
  );
});
it('flags millisecond values outside the timing API bounds without rounding them', () => {
  const rows = [...cues];
  rows[0] = { ...rows[0], start: -1 };
  rows[1] = { ...rows[1], end: 4000.5 };
  rows[4] = { ...rows[4], end: 86_400_000 };
  rows[5] = { ...rows[5], end: 86_400_001 };
  setup({ ...track, doc: { ...track.doc, cues: rows } });
  expect(screen.getByRole('alert')).toHaveTextContent('studio.timingRange');
  for (const n of [1, 2, 6]) expect(screen.getByText(new RegExp('#' + n + '$'))).toBeVisible();
  expect(screen.queryByText(/#5$/)).toBeNull();
  expect(api.post).not.toHaveBeenCalled();
});
it('explains the timing service limit without truncating the track', () => {
  const rows = Array.from({ length: 10_001 }, () => cues[0]);
  setup({ ...track, doc: { ...track.doc, cues: rows } });
  expect(screen.getByRole('alert')).toHaveTextContent('studio.timingTooMany');
  expect(api.post).not.toHaveBeenCalled();
  expect(edit).not.toHaveBeenCalled();
});
it('makes every invalid line reachable in a large track', () => {
  const rows = Array.from({ length: 60 }, () => ({ ...cues[0], end: cues[0].start }));
  setup({ ...track, doc: { ...track.doc, cues: rows } });
  fireEvent.click(screen.getByText('studio.moreAnalysis'));
  fireEvent.click(screen.getByText(/#60$/));
  expect(move).toHaveBeenCalledWith(59);
  expect(api.post).not.toHaveBeenCalled();
});

it('opens an unresolved cut at the affected lines without applying a guess', async () => {
  vi.mocked(api.post).mockResolvedValue({
    data: { source: 'embedded', kind: 'ambiguous_cut', rows: [], samples: [{ index: 4 }] },
  });
  setup();
  await screen.findByText('studio.timing_ambiguous_cut');
  fireEvent.click(screen.getByRole('button', { name: /#5$/ }));
  expect(move).toHaveBeenCalledWith(4);
  expect(screen.queryByText('studio.timingApply')).toBeNull();
  expect(edit).not.toHaveBeenCalled();
});

it('rechecks the cut against a locked sign after restoring its unchanged time', async () => {
  const rows = cues.map((c, i) => ({
    ...c,
    text: i === 2 ? '{\\an8}Sign' : c.text,
    start: i === 2 ? 3000 : c.start,
    end: i === 2 ? 6750 : c.end,
  }));
  vi.mocked(api.post).mockResolvedValue({
    data: {
      ...result,
      kind: 'cut',
      cuts: [7000],
      rows: rows.map((c, i) => [c.start, c.end].map(t => t - (i < 3 ? 800 : 400))),
    },
  });
  setup({ ...track, doc: { ...track.doc, cues: rows } });
  await screen.findByText('studio.timingLocked');
  expect(screen.queryByText('studio.timingApply')).toBeNull();
});
