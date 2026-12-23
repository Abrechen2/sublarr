import type { Cue } from './document';

// Leave ASS overrides, drawings, karaoke and explicitly protected cues untouched.
export function cleanDraft(source: Cue[], trim: boolean, overlap: boolean) {
  const changes: number[] = [];
  const rows = source.map((cue, i) => {
    if (cue.locked || /[{}\\]/.test(cue.text) || !cue.text.trim()) return cue;
    const text = trim
      ? cue.text
          .split('\n')
          .map(l => l.trimEnd())
          .join('\n')
      : cue.text;
    const next = source[i + 1];
    const delta = next ? cue.end - next.start : 0;
    const end =
      overlap && next && !next.locked && delta > 0 && delta <= 100 && next.start >= cue.start + 500
        ? next.start
        : cue.end;
    if (text === cue.text && end === cue.end) return cue;
    changes.push(i);
    return { ...cue, text, end };
  });
  return { source, rows, changes };
}
