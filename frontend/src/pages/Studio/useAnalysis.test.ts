import { it, expect } from 'vitest';
import { renderHook } from '@testing-library/react';
import { useAnalysis } from './useAnalysis';
import type { Track } from './workspace';
it('reuses reports when navigating but recomputes when text or language changes', () => {
  const tr: Track = {
    id: 'a',
    lang: 'de',
    role: 'dialog',
    format: 'srt',
    index: 0,
    doc: {
      newline: '\n',
      cues: [
        { start: 0, end: 1600, text: 'Where are you?' },
        { start: 1700, end: 3000, text: 'Hier.' },
      ],
    },
  };
  const h = renderHook((track: Track) => useAnalysis(track), { initialProps: tr });
  const original = h.result.current;
  expect(original.problems[0]).toContain('english');
  h.rerender({ ...tr, index: 1 });
  expect(h.result.current.report).toBe(original.report);
  h.rerender({ ...tr, lang: 'en' });
  expect(h.result.current.problems[0]).not.toContain('english');
  h.rerender({ ...tr, doc: { ...tr.doc, cues: [{ ...tr.doc.cues[0], text: '' }] } });
  expect(h.result.current.problems[0]).toContain('invalid');
});
