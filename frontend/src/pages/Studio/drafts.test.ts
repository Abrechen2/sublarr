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
const scene = {
  ...params,
  model: { ...params.model, word_timestamps: true },
  cues: [
    { text: 'Before', start: 1300, end: 2400 },
    params.cues[1],
    { text: 'After', start: 5200, end: 6900 },
  ],
};
it('uses two seconds of context but keeps only the unambiguous active line', async () => {
  const local = [
    '1\n00:00:00,300 --> 00:00:01,400\nBefore',
    '2\n00:00:02,100 --> 00:00:03,950\nこんにちは',
    '3\n00:00:04,200 --> 00:00:05,900\nAfter',
  ].join('\n\n');
  vi.mocked(api.post).mockResolvedValueOnce({ data: { srt: local } });
  const result = await speechDraft(scene, 'test', 1, false, false);
  expect(api.post).toHaveBeenLastCalledWith(
    '/studio/transcribe',
    expect.objectContaining({
      audio: 1,
      vad: false,
      start_ms: 1000,
      end_ms: 7000,
      word_timestamps: true,
    }),
    expect.anything()
  );
  expect(result.rows[1]).toEqual({ ...params.cues[1], text: '{\\pos(3,4)}こんにちは' });
  expect(result.review).toEqual([]);
});
it.each([
  '1\n00:00:00,300 --> 00:00:01,400\nWrong line',
  '1\n00:00:01,000 --> 00:00:04,500\nMultiple speakers',
  '1\n00:00:02,100 --> 00:00:02,750\nOne\n\n2\n00:00:02,900 --> 00:00:03,900\nTwo',
  '',
])('preserves the original for review on ambiguous or missing speech %s', async srt => {
  vi.mocked(api.post).mockResolvedValueOnce({ data: { srt } });
  const result = await speechDraft(scene, 'test', 1, true, false);
  expect(result.rows[1]).toBe(scene.cues[1]);
  expect(result.review).toEqual([1]);
});
it('does not send locked dialogue or invalid language tags to a model', async () => {
  vi.clearAllMocks();
  await expect(speechDraft({ ...scene, source: 'und' }, 'test', 1, true, false)).rejects.toThrow(
    'language'
  );
  await expect(
    speechDraft(
      { ...scene, cues: scene.cues.map(c => ({ ...c, locked: true })) },
      'test',
      1,
      true,
      false
    )
  ).rejects.toThrow('complex');
  expect(api.post).not.toHaveBeenCalled();
});
it('retains a mixed-script suggestion for manual review', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({ data: { lines: [{ text: 'يקסם', review: false }] } });
  const result = await translateDraft(params, 'ar');
  expect(result.review).toEqual([1]);
  expect(result.rows[1].text).toContain('يקסם');
});
it('preserves the original if only the neighbouring text matches', async () => {
  vi.mocked(api.post).mockResolvedValueOnce({
    data: { srt: '1\n00:00:02,100 --> 00:00:03,950\nAfter!' },
  });
  const result = await speechDraft(scene, 'test', 1, true, false);
  expect(result.review).toEqual([1]);
  expect(result.rows).toEqual(scene.cues);
});
