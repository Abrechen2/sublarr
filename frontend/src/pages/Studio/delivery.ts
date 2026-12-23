import { invalid, time, visible, type Cue } from './document';
import type { Track } from './workspace';

export const profiles = { standard: [20, 45], compact: [17, 42], slow: [13, 37] } as const;
export type Profile = keyof typeof profiles;
export const destinations = {
  opensubtitles: 'https://www.opensubtitles.org/en/upload',
  subdl: 'https://subdl.com/',
  subsource: 'https://subsource.net/upload',
  youtube: 'https://studio.youtube.com/',
  amara: 'https://amara.org/',
};

export function plainExport(cues: Cue[], format: 'srt' | 'vtt') {
  const vtt = format === 'vtt';
  const stamp = (n: number) => (vtt ? time(n).replace(',', '.') : time(n));
  if (!cues.length) throw Error('empty');
  let last = -1;
  const blocks = cues.map((c, i) => {
    if (invalid(c) || /\\p[1-9]/i.test(c.text) || (vtt && c.start < last)) throw Error('invalid');
    last = c.start;
    const lines = visible(c.text).split('\n');
    if (lines.some(line => !line.trim() || /[\r\0]/.test(line))) throw Error('blank');
    const body = lines.join('\n');
    return [
      String(i + 1),
      stamp(c.start) + ' --> ' + stamp(c.end),
      vtt ? body.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;') : body,
    ].join('\n');
  });
  return (vtt ? 'WEBVTT\n\n' : '') + blocks.join('\n\n') + '\n';
}

// Use two corresponding points to correct both offset and constant clock drift.
export function align(cues: Cue[], a: number, b: number, x: number, y: number) {
  if (![a, b, x, y].every(Number.isSafeInteger) || a >= b || x >= y) return;
  const map = (n: number) => Math.round(x + ((n - a) * (y - x)) / (b - a));
  const rows = cues.map(c =>
    c.locked ? c : { ...c, start: map(c.start), end: map(c.end), accepted: false }
  );
  return rows.some(invalid) ? undefined : rows;
}

export function linkedTimes(track: Track, parent?: Track) {
  if (!parent || parent.id !== track.parent) return;
  const refs = new Map(parent.doc.cues.map(c => [c.id, c]));
  const seen = new Set<string>();
  const rows = [];
  for (const cue of track.doc.cues) {
    if (!cue.from || seen.has(cue.from)) return;
    const ref = refs.get(cue.from);
    if (!ref || ref.text !== cue.baseline || invalid(ref)) return;
    seen.add(cue.from);
    rows.push(cue.locked ? cue : { ...cue, start: ref.start, end: ref.end, accepted: false });
  }
  return rows;
}
