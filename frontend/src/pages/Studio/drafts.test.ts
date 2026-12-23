import { it, expect, vi } from 'vitest';
import { api } from '@/api/core';
import { segments, translateDraft, speechDraft } from './drafts';
vi.mock('@/api/core', () => ({ api: { post: vi.fn() } }));
const srt = '1\n00:00:00,250 --> 00:00:02,000\nこんにちは';
const params = {
  model: { name: 'example', local: true, id: 'test', limit: 8 },
  cues: ['Before', '{\\pos(3,4)}Hello', 'After'].map(text => ({ text, start: 3000, end: 5000 })),
  index: 1,
  whole: false,
  source: 'en',
  signal: new AbortController().signal,
  progress: vi.fn(),
};
it('offsets and clips the final transcript at the end of the video', () => {
  expect(segments(srt, 60000, 61000)).toEqual([{ start: 60250, end: 61000, text: 'こんにちは' }]);
});
it('sends dialogue and context, keeps timing and positioning in a separate draft', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({
    data: { lines: [{ text: 'Hallo', review: false }] },
  });
  const result = await translateDraft(params, 'de');
  expect(api.post).toHaveBeenLastCalledWith(
    '/studio/translate',
    expect.objectContaining({ before: ['Before'], after: ['After'], lines: ['Hello'] }),
    expect.anything()
  );
  expect(result.rows[1]).toEqual({ ...params.cues[1], text: '{\\pos(3,4)}Hallo' });
  expect(params.cues[1].text).toContain('Hello');
});
it('keeps flagged lines and karaoke unchanged', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({ data: { lines: [{ text: 'No', review: true }] } });
  const cues = [params.cues[1], { ...params.cues[2], text: '{\\k15}Yes' }];
  const result = await translateDraft({ ...params, whole: true, cues }, 'de');
  expect(result.review.sort()).toEqual([0, 1]);
  expect(result.rows).toEqual(cues);
});
it('transcribes the selected track without altering the input', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({ data: { srt } });
  const result = await speechDraft(params, 'test', 1, false, false);
  expect(api.post).toHaveBeenLastCalledWith(
    '/studio/transcribe',
    expect.objectContaining({ audio: 1, vad: false, start_ms: 3000, end_ms: 5000 }),
    expect.anything()
  );
  expect(result.rows[1].text).toBe('{\\pos(3,4)}こんにちは');
});
it('retains a mixed-script suggestion for manual review', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({ data: { lines: [{ text: 'يקסם', review: false }] } });
  const result = await translateDraft(params, 'ar');
  expect(result.review).toEqual([1]);
  expect(result.rows[1].text).toContain('يקסם');
});
