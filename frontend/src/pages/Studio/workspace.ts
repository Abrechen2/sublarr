import { leftover, joined } from './analysis';
import { profiles, type Profile } from './delivery';
import { mixedScriptWord, isTag, boundary, countText, type Direction } from './language';
import { dialogue, editDialogue, invalid, visible, type Cue, type TrackDoc } from './document';
import { geometry, placement } from './placement';
import type { Project } from './index';

export const uid = () =>
  Array.from(crypto.getRandomValues(new Uint32Array(4)), x => x.toString(16).padStart(8, '0')).join(
    ''
  );
export const roles = ['dialog', 'forced', 'sdh', 'sign', 'song'] as const;
export type Track = {
  id: string;
  doc: TrackDoc;
  lang: string;
  direction?: Direction;
  profile?: Profile;
  role: (typeof roles)[number];
  format: 'ass' | 'srt';
  index: number;
  parent?: string;
  model?: string;
};
export type Book = { tracks: Track[]; active: number; glossary: string };
export type Snapshot = {
  id: string;
  revision: number;
  time: number;
  project: Project;
  book: Book;
  query: string;
  at: number;
  audio: number;
};
export function initial(project: Project): Book {
  const parts = project.name.replace(/\.(ass|srt)$/i, '').split('.');
  const last = parts.at(-1)?.toLowerCase() ?? '';
  const role =
    roles.find(x => x === last) ??
    (last === 'signs'
      ? 'sign'
      : last === 'hi' && parts.length >= 3 && isTag(parts.at(-2) ?? '')
        ? 'sdh'
        : 'dialog');
  if (role !== 'dialog') parts.pop();
  const lang = parts.length > 1 && isTag(parts.at(-1)!) ? parts.at(-1)! : '';
  const cues = project.doc.cues.map(c => ({ ...c, id: uid() }));
  return {
    active: 0,
    glossary: '',
    tracks: [
      {
        id: uid(),
        index: project.startIndex ?? 0,
        lang: /^(ass|srt|mkv|mp4)$/i.test(lang) ? '' : lang,
        role,
        format: project.doc.ass ? 'ass' : 'srt',
        doc: { ...project.doc, cues },
      },
    ],
  };
}
export function current(book: Book) {
  return book.tracks[book.active];
}
export function change(book: Book, props: Partial<Track>): Book {
  return {
    ...book,
    tracks: book.tracks.map((tr, i) => (i === book.active ? { ...tr, ...props } : tr)),
  };
}
export function addTrack(
  book: Book,
  doc: TrackDoc,
  lang: string,
  source: boolean,
  model?: string,
  review: number[] = []
): Book {
  const tr = current(book);
  const cues = doc.cues.map((c, i) => {
    const original = source ? tr.doc.cues[i] : undefined;
    return {
      ...c,
      id: uid(),
      from: original?.id,
      baseline: original?.text,
      review: review.includes(i),
      accepted: false,
    };
  });
  return {
    ...book,
    active: book.tracks.length,
    tracks: [
      ...book.tracks,
      {
        ...tr,
        direction: lang === tr.lang ? tr.direction : undefined,
        parent: source ? tr.id : undefined,
        model,
        id: uid(),
        lang,
        index: 0,
        doc: { ...doc, cues },
      },
    ],
  };
}
export function findings(track: Track, parent?: Track) {
  const layout = geometry(track.doc.ass);
  const [speed, width] = profiles[track.profile ?? 'standard'];
  const origins = new Map(parent?.doc.cues.map(c => [c.id, c]));
  const rows = track.doc.cues;
  const problems = rows.map(c => {
    const text = visible(c.text);
    const lines = text.split('\n');
    const result: string[] = [];
    if (
      invalid(c) ||
      !text.trim() ||
      (track.format === 'ass' && Math.floor(c.start / 10) >= Math.floor(c.end / 10))
    )
      result.push('invalid');
    if (c.from && origins.get(c.from)?.text !== c.baseline) result.push('changed');
    if (c.review) result.push('check');
    if (track.format === 'srt' && lines.some(line => !line.trim()) && !result.includes('invalid'))
      result.push('invalid');
    if (c.accepted) return result;
    if (mixedScriptWord(text)) result.push('mixedScript');
    const length = lines.length === 1 || track.role === 'dialog' ? countText(text) : 0;
    if (track.role === 'dialog' && length * 1000 > speed * (c.end - c.start)) result.push('fast');
    if (
      lines.length === 1
        ? length > width
        : lines.length > 2 || lines.some(x => countText(x) > width)
    )
      result.push('long');
    if (track.role === 'dialog' || track.role === 'sdh') {
      if (leftover(text, track.lang)) result.push('english');
      if (/^de(?:-|$)/i.test(track.lang) && joined(text)) result.push('joined');
    }
    if (track.format === 'ass') {
      const p = placement(layout, c, c.start);
      if (p.unsafe) result.push('unsafe');
      if (p.point.x < 0 || p.point.y < 0 || p.point.x > layout.w || p.point.y > layout.h)
        result.push('bounds');
      const style =
        c.meta?.[0] ?? (c.row !== undefined ? track.doc.ass?.[c.row]?.split(',')[3] : undefined);
      if (style && !layout.styles.has(style.trim())) result.push('styleMissing');
    }
    return result;
  });
  if (track.role === 'dialog') {
    let prev = -1;
    for (const i of rows.map((_, i) => i).sort((a, b) => rows[a].start - rows[b].start)) {
      const c = rows[i];
      if (/\\(?:pos|move|k|an[789]|p1)/i.test(c.text)) continue;
      if (prev >= 0 && rows[prev].end > c.start + 30 && !c.accepted) problems[i].push('overlap');
      if (prev < 0 || rows[prev].end < c.end) prev = i;
    }
  }
  return problems;
}
export function splitLine(c: Cue, pos: number, at: number): Cue[] | undefined {
  const txt = dialogue(c.text);
  if (
    c.locked ||
    !txt.slice(0, pos).trim() ||
    !txt.slice(pos).trim() ||
    /[{}]/.test(c.text.replace(/^(?:\{[^{}]*\})+/, '')) ||
    /\\(?:k|move|t\(|p1)/i.test(c.text) ||
    !boundary(txt, pos)
  )
    return;
  const middle =
    at > c.start && at < c.end ? at : Math.round(c.start + ((c.end - c.start) * pos) / txt.length);
  if (Math.min(middle - c.start, c.end - middle) < 10) return;
  return [
    { ...c, end: middle, text: editDialogue(c.text, txt.slice(0, pos).trimEnd()), accepted: false },
    {
      ...c,
      start: middle,
      id: uid(),
      text: editDialogue(c.text, txt.slice(pos).trimStart()),
      accepted: false,
    },
  ];
}
export function replaceInTrack(
  track: Track,
  search: string,
  replacement: string,
  excluded: number[]
) {
  return track.doc.cues.map((c, i) => {
    if (c.locked || excluded.includes(i) || !search || /\\(?:k|p1)/i.test(c.text)) return c;
    const txt = dialogue(c.text);
    const next = txt.split(search).join(replacement);
    return next === txt ? c : { ...c, text: editDialogue(c.text, next), accepted: false };
  });
}
