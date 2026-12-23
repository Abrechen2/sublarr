import { ASS_HEADER } from '@/lib/subtitleUtils';
export type Cue = {
  id?: string;
  locked?: boolean;
  accepted?: boolean;
  review?: boolean;
  from?: string;
  baseline?: string;
  meta?: string[];
  layer?: number;
  start: number;
  end: number;
  text: string;
  row?: number;
  positioned?: boolean;
};
export type TrackDoc = { cues: Cue[]; ass?: string[]; newline: string };
export function time(ms: number, ass = false) {
  const n = ass ? Math.floor(ms / 10) * 10 : ms;
  const lead = (v: number) => String(v).padStart(2, '0');
  return (
    [
      ass ? Math.floor(n / 3600000) : lead(Math.floor(n / 3600000)),
      lead(Math.floor(n / 60000) % 60),
      lead(Math.floor(n / 1000) % 60),
    ].join(':') + (ass ? '.' + lead((n % 1000) / 10) : ',' + String(n % 1000).padStart(3, '0'))
  );
}
export function parseTime(value: string) {
  const m = /^(\d{1,2}):([0-5]\d):([0-5]\d)[.,](\d{1,3})$/.exec(value.trim());
  if (!m) throw Error('time');
  return (
    Number(m[1]) * 3600000 +
    Number(m[2]) * 60000 +
    Number(m[3]) * 1000 +
    Number(m[4].padEnd(3, '0'))
  );
}
function fields(s: string) {
  const m = /^(\s*Dialogue:\s*)([^,]*),([^,]*),([^,]*),((?:[^,]*,){6})(.*)$/i.exec(s);
  if (!m) throw Error('dialogue');
  return m;
}
export function readDoc(raw: string): TrackDoc {
  if (raw.length > 5000000 || raw.includes('\uFFFD') || raw.includes('\0')) throw Error('encoding');
  const newline = raw.includes('\r\n') ? '\r\n' : '\n';
  const text = raw.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
  const cues: Cue[] = [];
  if (/^\s*\[Events\]\s*$/im.test(text)) {
    const ass = text.split('\n');
    let events = false;
    ass.forEach((s, row) => {
      if (/^\s*\[/.test(s)) events = s.trim().toLowerCase() === '[events]';
      if (!events) return;
      if (
        /^\s*Format:/i.test(s) &&
        !/^format:layer,start,end,style,(name|actor),marginl,marginr,marginv,effect,text$/.test(
          s.replace(/\s/g, '').toLowerCase()
        )
      )
        throw Error('format');
      if (!/^\s*Dialogue:/i.test(s)) return;
      const m = fields(s);
      cues.push({
        row,
        start: parseTime(m[3]),
        end: parseTime(m[4]),
        text: m[6].replace(/\\N/g, '\n'),
      });
    });
    if (!cues.length) throw Error('empty');
    return { ass, cues, newline };
  }
  for (const block of text.trim().split(/\n[ \t]*\n+/)) {
    const lines = block.split('\n');
    if (/^\d+$/.test(lines[0].trim())) lines.shift();
    const pair = lines.shift()?.split(/\s*-->\s*/);
    if (pair?.length !== 2 || !lines.length) throw Error('srt');
    cues.push({ start: parseTime(pair[0]), end: parseTime(pair[1]), text: lines.join('\n') });
  }
  return { cues, newline };
}
export const visible = (s: string) =>
  s
    .replace(/\{[^}]*\}/g, '')
    .replace(/\\[nN]/g, '\n')
    .replace(/\\h/g, ' ')
    .replace(/<\/?(?:i|b|u|s|font)(?:\s[^>]*)?>/gi, '');
export function invalid(c: Cue) {
  return (
    !Number.isInteger(c.start) ||
    !Number.isInteger(c.end) ||
    c.start < 0 ||
    c.end > 359999999 ||
    c.end <= c.start ||
    !c.text.trim() ||
    (!!c.positioned && !visible(c.text).trim())
  );
}
export function serialize(doc: TrackDoc, format: 'ass' | 'srt') {
  const { cues, ass, newline } = doc;
  if (!cues.length || cues.some(invalid)) throw Error('invalid');
  if (format === 'srt') {
    return (
      cues
        .map((c, i) => {
          const text = ass || c.positioned ? visible(c.text) : c.text;
          if (!text.trim() || text.split('\n').some(l => !l.trim())) throw Error('blank');
          return [
            i + 1,
            time(c.start) + ' --> ' + time(c.end),
            text.split('\n').join(newline),
          ].join(newline);
        })
        .join(newline + newline) + newline
    );
  }
  const rows = cues.map(c => {
    const start = time(c.start, true),
      end = time(c.end, true);
    if (start === end) throw Error('duration');
    const m = ass && c.row !== undefined ? fields(ass[c.row]) : undefined;
    const body = ass ? c.text : c.text.replace(/<\/?(?:i|b|u|s|font)(?:\s[^>]*)?>/gi, '');
    if (c.meta && (c.meta.length !== 6 || c.meta.some(x => /[,\n\r]/.test(x))))
      throw Error('metadata');
    const meta = c.meta ? c.meta.join(',') + ',' : (m?.[5] ?? 'Default,,0,0,0,,');
    return (
      (m?.[1] ?? 'Dialogue: ') +
      (c.layer ?? m?.[2] ?? 0) +
      ',' +
      (m && parseTime(m[3]) === c.start ? m[3] : start) +
      ',' +
      (m && parseTime(m[4]) === c.end ? m[4] : end) +
      ',' +
      meta +
      body.replace(/\n/g, '\\N')
    );
  });
  if (!ass) return (ASS_HEADER + rows.join('\n') + '\n').replace(/\n/g, newline);
  let events = false,
    last = -1,
    used = 0;
  const output: string[] = [];
  for (const s of ass) {
    if (/^\s*\[/.test(s)) events = s.trim().toLowerCase() === '[events]';
    if (events && /^\s*Dialogue:/i.test(s)) {
      if (used < rows.length) output.push(rows[used++]);
      last = output.length;
    } else output.push(s);
  }
  if (used < rows.length) output.splice(last, 0, ...rows.slice(used));
  return output.join(newline);
}

// Keep override blocks anchored to the unchanged text on either side of an edit.
const commands = /\{[^{}]*\}|<\/?(?:i|b|u|s|font)(?:\s[^>]*)?>/gi;
export function dialogue(source: string) {
  return source.replace(commands, '');
}
export function editDialogue(source: string, next: string) {
  const before = dialogue(source);
  if (before === next) return source;
  let left = 0,
    right = 0;
  while (left < Math.min(before.length, next.length) && before[left] === next[left]) left++;
  while (
    right < Math.min(before.length, next.length) - left &&
    before.at(-1 - right) === next.at(-1 - right)
  )
    right++;
  let out = '',
    sourcePos = 0,
    displayPos = 0,
    cursor = 0;
  for (const match of source.matchAll(commands)) {
    displayPos += match.index - sourcePos;
    sourcePos = match.index + match[0].length;
    const pos =
      displayPos === 0
        ? 0
        : displayPos === before.length
          ? next.length
          : displayPos <= left
            ? displayPos
            : displayPos >= before.length - right
              ? next.length - (before.length - displayPos)
              : Math.min(displayPos, next.length - right);
    const safePos = /[\uDC00-\uDFFF]/.test(next.charAt(pos)) ? pos - 1 : pos;
    out += next.slice(cursor, safePos) + match[0];
    cursor = safePos;
  }
  return out + next.slice(cursor);
}
