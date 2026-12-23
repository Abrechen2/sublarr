import { placement, positionText, type Geometry } from './placement';
import { dialogue, type Cue } from './document';
export const properties = {
  bord: [0, 40, 2],
  shad: [0, 40, 2],
  blur: [0, 30, 0],
  frz: [-360, 360, 0],
  frx: [-180, 180, 0],
  fry: [-180, 180, 0],
  fscx: [1, 800, 100],
  fscy: [1, 800, 100],
  fsp: [-20, 80, 0],
};
export function override(text: string, key: string, value: string) {
  const prefix = text.match(/^(?:\{[^{}]*\})*/)?.[0] ?? '';
  const match = new RegExp('\\\\' + key + '(?:\\([^()]*\\)|[^\\\\{}()]*)', 'gi');
  if (
    /\\t\s*\(/.test(prefix) ||
    match.test(
      text
        .slice(prefix.length)
        .match(/\{[^{}]*\}/g)
        ?.join('') ?? ''
    )
  )
    return text;
  const clean = prefix.replace(match, '').replaceAll('{}', '');
  return (value ? '{\\' + key + value + '}' : '') + clean + text.slice(prefix.length);
}
export function motion(layout: Geometry, c: Cue, x: number, y: number) {
  const p = placement(layout, c, c.start);
  if (p.unsafe || ![x, y].every(Number.isFinite)) return c.text;
  const start = p.point;
  if (p.motion)
    return c.text.replace(
      /\\move\s*\([^)]*\)/i,
      '\\move(' + [...p.values.slice(0, 2), x, y, ...p.values.slice(4)].join(',') + ')'
    );
  return positionText(c.text, p, start).replace(
    /\\pos\s*\([^)]*\)/i,
    '\\move(' + [start.x, start.y, x, y].join(',') + ')'
  );
}
export function syllables(c: Cue) {
  const list = Array.from(c.text.matchAll(/\{\\(k|K|kf|ko)(\d+)\}([^{}]*)/g));
  if (list.length) return list.map(m => ({ text: m[3], time: Number(m[2]), type: m[1] }));
  const words = dialogue(c.text).match(/\S+\s*/gu) ?? [];
  const duration = Math.floor((c.end - c.start) / 10);
  return words.map((text, i) => ({
    text,
    time:
      Math.floor(((i + 1) * duration) / words.length) - Math.floor((i * duration) / words.length),
    type: 'kf',
  }));
}
export function karaoke(c: Cue, words: ReturnType<typeof syllables>) {
  const clean = c.text.replace(/\{\\(?:k|K|kf|ko)\d+\}/g, '');
  const prefix = clean.match(/^(?:\{[^{}]*\})*/)?.[0] ?? '';
  if (
    /[{}]/.test(clean.slice(prefix.length)) ||
    !words.length ||
    words.some(w => w.time < 1 || !Number.isInteger(w.time) || /[{}]/.test(w.text))
  )
    throw Error('syllables');
  if (words.reduce((sum, w) => sum + w.time, 0) > Math.floor((c.end - c.start) / 10))
    throw Error('duration');
  return prefix + words.map(w => '{\\' + w.type + w.time + '}' + w.text).join('');
}

export function transferKaraoke(source: Cue, target: Cue) {
  if (target.locked || !/\{\\(?:k|K|kf|ko)\d+\}/.test(source.text)) throw Error('timing');
  const from = syllables(source),
    to = syllables(target);
  if (from.length !== to.length) throw Error('count');
  return karaoke(
    target,
    to.map((w, i) => ({ ...w, time: from[i].time, type: from[i].type }))
  );
}
