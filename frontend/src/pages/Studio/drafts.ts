import { isAxiosError } from 'axios';
import { api } from '@/api/core';
import { readDoc, visible, editDialogue, invalid, type Cue } from './document';

export type Model = { id: string; name: string; local: boolean; limit?: number };
export type Draft = { rows: Cue[]; review: number[]; focus: number; replace: boolean };
export type Settings = {
  model: Model;
  cues: Cue[];
  index: number;
  whole: boolean;
  source: string;
  signal: AbortSignal;
  progress: (value: number) => void;
};
export function segments(srt: string, offset: number, end: number) {
  if (!srt.trim()) return [];
  const doc = readDoc(srt);
  if (doc.ass) throw Error('unexpected document');
  return doc.cues
    .map(c => ({
      start: offset + c.start,
      end: Math.min(end, offset + c.end),
      text: visible(c.text).trim(),
    }))
    .filter(c => !invalid(c));
}
const plain = (c: Cue) => visible(c.text).replace(/\s+/g, ' ').trim();
const complex = (c: Cue) => /\\(?:[kK][fo]?\d|p[1-9])/.test(c.text);
function wrap(source: string, text: string) {
  if (!source.includes('\n') || text.length < 22) return text;
  const spaces = Array.from(text.matchAll(/ /g), m => m.index);
  if (!spaces.length) return text;
  const pos = spaces.reduce((a, b) =>
    Math.abs(a - text.length / 2) < Math.abs(b - text.length / 2) ? a : b
  );
  return text.slice(0, pos) + '\n' + text.slice(pos + 1);
}
async function wait(start: number, ms: number, signal: AbortSignal) {
  const delay = ms - (Date.now() - start);
  if (delay > 0) await new Promise<void>(resolve => setTimeout(resolve, delay));
  signal.throwIfAborted();
}
export async function translateDraft(
  { model, cues, index, source, whole, progress, signal }: Settings,
  target: string
): Promise<Draft> {
  const rows = cues.slice();
  const review: number[] = [];
  const ids = cues.flatMap((c, i) => {
    if (!whole && index !== i) return [];
    if (!plain(c) || plain(c).length > 1500 || complex(c)) {
      review.push(i);
      return [];
    }
    return [i];
  });
  if (!ids.length) throw Error('no dialogue');
  const batch = model.limit || 1;
  let failures = 0;
  for (let pos = 0; pos < ids.length; pos += batch) {
    const start = Date.now();
    const group = ids.slice(pos, pos + batch);
    const from = group[0],
      to = group[group.length - 1];
    try {
      const { data } = await api.post<{ lines: { text: string; review: boolean }[] }>(
        '/studio/translate',
        {
          backend: model.id,
          source,
          target,
          lines: group.map(i => plain(cues[i])),
          before: cues
            .slice(Math.max(0, from - 2), from)
            .map(plain)
            .filter(value => value.length > 0 && value.length <= 1500),
          after: cues
            .slice(to + 1, to + 3)
            .map(plain)
            .filter(value => value.length > 0 && value.length <= 1500),
        },
        { signal, timeout: 180000 }
      );
      if (data.lines.length !== group.length) throw Error('missing lines');
      group.forEach((i, j) => {
        const line = data.lines[j];
        if (line.review) {
          review.push(i);
          return;
        }
        const c = cues[i];
        rows[i] = { ...c, text: editDialogue(c.text, wrap(c.text, line.text)) };
      });
      failures = 0;
    } catch (e) {
      // Preserve the original for a rejected batch. Stop on repeated provider errors.
      if (!whole || !isAxiosError(e) || e.response?.status !== 422 || ++failures > 1) throw e;
      review.push(...group);
    }
    progress(Math.round((100 * (pos + group.length)) / ids.length));
    if (pos + batch < ids.length) await wait(start, 1050, signal);
  }
  return { rows, review, focus: whole ? 0 : index, replace: false };
}
export async function speechDraft(
  { model, cues, index, whole, source, signal, progress }: Settings,
  path: string,
  audio: number,
  vad: boolean,
  minute: boolean
): Promise<Draft> {
  const cue = cues[index];
  const replace = whole || minute;
  const rows: Cue[] = [];
  const first = whole ? 0 : cue.start;
  let end = whole ? 60000 : minute ? first + 60000 : cue.end;
  if (end - first < 100 || (!replace && end - first > 90000)) throw Error('duration');
  for (let start = first; start < end; start += 60000) {
    const at = Date.now();
    const last = replace ? Math.min(end, start + 60000) : end;
    const { data } = await api.post<{ srt: string; duration: number | null }>(
      '/studio/transcribe',
      {
        backend: model.id,
        path,
        audio,
        language: source,
        vad,
        start_ms: start,
        end_ms: last,
        include_duration: whole && start === 0,
      },
      { signal, timeout: 300000 }
    );
    if (whole && start === 0) {
      if (!data.duration) throw Error('unknown duration');
      end = data.duration;
    }
    rows.push(...segments(data.srt, start, Math.min(end, last)));
    progress(Math.min(100, Math.round((100 * (last - first)) / (end - first))));
    if (last >= end || end - last < 100) break;
    await wait(at, 4100, signal);
  }
  if (!rows.length) throw Error('silent');
  if (replace) return { rows, review: [], focus: 0, replace };
  if (complex(cue)) throw Error('complex');
  const text = editDialogue(cue.text, rows.map(plain).join(' '));
  return {
    rows: cues.map((c, i) => (i === index ? { ...c, text } : c)),
    focus: index,
    review: [],
    replace,
  };
}
