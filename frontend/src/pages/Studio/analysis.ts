import { visible, type Cue } from './document';
import type { Track } from './workspace';
export type Span = { start: number; end: number };
export type Evidence = { speech?: Span[]; scenes?: number[] };
export type Notice = Span & {
  code: string;
  index?: number;
  sourceIndex?: number;
  text: string;
  delta?: number;
};
export const normalized = (text: string) =>
  visible(text)
    .normalize('NFKC')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();
export function leftover(text: string, lang: string) {
  if (!/^de(?:-|$)/i.test(lang)) return false;
  const words = text.toLowerCase().match(/[\p{L}]+(?:['’]\p{L}+)*/gu) ?? [];
  const hits = new Set(
    words.filter(w =>
      /^(?:you|your|are|there|the|this|that|wasn't|were|she|they|and|what|with|don't|have|why|it|is|how|come|back|tomorrow|leave|alone|please|where|when|would|could|here|stay|let|going|know|did|does|can|can't|just|get|take|want|need|right|now|listen|wait|stop|look|for|help|again|should|give|think|something|everything|it's|i'm|we|he|his|her|from|out|about|walk|away)$/.test(
        w
      )
    )
  );
  return hits.size >= 2 && hits.size >= words.length * 0.24;
}
export function joined(text: string) {
  return /(?:^|[^\p{L}])(?:Am|Im|Das|Der|Die|Ein|Eine|Zum|Zur|Mit|Auf|Von|Für|Beim|Nach|Aus|Ist|Und|Kein|Dein|Mein)[A-ZÄÖÜ][a-zäöüß]{2,}/u.test(
    text
  );
}
export function spoken(c: Cue) {
  return !!visible(c.text).trim() && !/\\(?:pos\(|move\(|k[fo]?\d|p[1-9]|an[789])/i.test(c.text);
}
function merge(rows: Span[]) {
  const out: Span[] = [];
  for (const r of rows.filter(x => x.end > x.start).sort((a, b) => a.start - b.start)) {
    const prev = out.at(-1);
    if (prev && prev.end >= r.start) prev.end = Math.max(prev.end, r.end);
    else out.push({ start: r.start, end: r.end });
  }
  return out;
}
function subtract(speech: Span[], dialogue: Span[]) {
  const gaps: Span[] = [];
  let i = 0;
  for (const s of merge(speech)) {
    let cursor = s.start;
    while (i < dialogue.length && dialogue[i].end + 200 <= cursor) i++;
    for (let j = i; j < dialogue.length && dialogue[j].start - 200 < s.end; j++) {
      const d = dialogue[j];
      if (d.start - 200 > cursor) gaps.push({ start: cursor, end: d.start - 200 });
      cursor = Math.max(cursor, d.end + 200);
      if (cursor >= s.end) break;
    }
    if (cursor < s.end) gaps.push({ start: cursor, end: s.end });
  }
  return gaps.filter(g => g.end - g.start >= 1500);
}
export function analyze(track: Track, flags: string[][], source?: Track, evidence?: Evidence) {
  const rows = track.doc.cues;
  const dialogue = ['dialog', 'sdh'].includes(track.role);
  const notices: Notice[] = [];
  rows.forEach((c, index) => {
    for (const code of flags[index] ?? [])
      notices.push({ start: c.start, end: c.end, code, index, text: visible(c.text) });
  });
  const checked =
    !!source && dialogue && ['dialog', 'sdh'].includes(source.role) && source.id !== track.id;
  const byTime: { c: Cue; i: number }[] = [];
  const linked = new Map<string, number[]>();
  if (checked || (dialogue && evidence?.speech?.length)) {
    rows.forEach((c, i) => {
      if (!spoken(c)) return;
      byTime.push({ c, i });
      if (checked && c.from) {
        const ids = linked.get(c.from);
        if (ids) ids.push(i);
        else linked.set(c.from, [i]);
      }
    });
  }
  const covered = merge(byTime.map(x => x.c));
  let missing = 0,
    compared = 0;
  if (source && checked) {
    const originals = source.doc.cues
      .map((c, i) => ({ c, i }))
      .filter(({ c }) => spoken(c))
      .sort((a, b) => a.c.start - b.c.start);
    byTime.sort((a, b) => a.c.start - b.c.start);
    let cursor = 0,
      k = 0;
    const shifts = new Map<number, { delta: number; i: number }[]>();
    const different =
      !!track.lang && !!source.lang && track.lang.split('-')[0] !== source.lang.split('-')[0];
    for (const { c, i } of originals) {
      compared++;
      const base = { sourceIndex: i, text: visible(c.text), start: c.start, end: c.end };
      while (cursor < covered.length && covered[cursor].end <= c.start) cursor++;
      while (k < byTime.length && byTime[k].c.end <= c.start) k++;
      const ids = c.id ? linked.get(c.id) : undefined;
      let index = ids?.[0];
      if (!ids) {
        let overlap = 0;
        for (let j = cursor; j < covered.length && covered[j].start < c.end; j++)
          overlap += Math.min(c.end, covered[j].end) - Math.max(c.start, covered[j].start);
        if (overlap < Math.min(300, (c.end - c.start) * 0.3)) {
          missing++;
          notices.push({ ...base, code: 'missingLine' });
          continue;
        }
        // A trailing fragment from the previous sentence must not hide a better match.
        let best = 0;
        for (let j = k; j < byTime.length && byTime[j].c.start < c.end; j++) {
          const candidate = byTime[j];
          const duration = Math.min(c.end, candidate.c.end) - Math.max(c.start, candidate.c.start);
          if (duration > best) {
            index = candidate.i;
            best = duration;
            if (best === c.end - c.start) break;
          }
        }
      }
      if (index === undefined) continue;
      const target = rows[index];
      if (ids?.length === 1) {
        const bucket = Math.floor(c.start / 60000);
        if (!shifts.has(bucket)) shifts.set(bucket, []);
        shifts.get(bucket)!.push({ delta: target.start - c.start, i: index });
      }
      const text = normalized(c.text);
      if (
        different &&
        !target.accepted &&
        text.length >= 8 &&
        /\p{L}/u.test(text) &&
        normalized(target.text) === text
      )
        notices.push({ ...base, code: 'copiedLine', index, start: target.start, end: target.end });
    }
    for (const group of shifts.values()) {
      if (group.length < 3) continue;
      const sorted = group.map(x => x.delta).sort((a, b) => a - b);
      const delta = sorted[Math.floor(sorted.length / 2)];
      if (
        Math.abs(delta) < 500 ||
        group.filter(x => Math.abs(x.delta - delta) < 200).length < group.length * 0.75
      )
        continue;
      const index = group[0].i;
      notices.push({
        index,
        start: rows[index].start,
        end: rows[index].end,
        text: visible(rows[index].text),
        code: 'shifted',
        delta,
      });
    }
  }
  const uncovered = dialogue && evidence?.speech ? subtract(evidence.speech, covered) : [];
  for (const gap of uncovered) notices.push({ ...gap, code: 'speechGap', text: '' });
  return {
    notices: notices.sort((a, b) => a.start - b.start),
    total: rows.length,
    missing,
    compared,
    checked,
    uncovered,
  };
}
