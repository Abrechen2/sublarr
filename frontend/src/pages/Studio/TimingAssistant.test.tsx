import { it, expect, vi, beforeEach } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen, fireEvent } from '@testing-library/react';
import { api } from '@/api/core';
import { TimingAssistant } from './TimingAssistant';
import type { Track } from './workspace';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/api/core', () => ({ api: { post: vi.fn(), get: vi.fn() } }));
const edit = vi.fn();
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
function setup() {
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
          pause={() => {}}
        />
      </QueryClientProvider>
    );
  }
  const view = render(panel(track));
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
