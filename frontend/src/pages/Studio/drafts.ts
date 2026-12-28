import { normalized } from './analysis';
import { mixedScriptWord, spokenLanguage } from './language';
import { saveJob, type Cache } from './storage';
async function part<T>(settings: Settings, key: string, load: () => Promise<{ data: T }>) {
  const { signal, cache, projectId } = settings;
  signal.throwIfAborted();
  if (cache?.parts[key]) return { data: cache.parts[key] as T, cached: true };
  const { data } = await load();
  signal.throwIfAborted();
  if (cache && projectId) {
    cache.parts[key] = data;
    await saveJob(projectId, cache);
  }
  return { data, cached: false };
}
import { isAxiosError } from 'axios';
import { api } from '@/api/core';
import { readDoc, visible, editDialogue, invalid, type Cue } from './document';

export function speechBusy(error: unknown) {
  return isAxiosError(error) && error.response?.status === 429;
}

export type Model = {
  reviewer?: boolean;
  word_timestamps?: boolean;
  id: string;
  name: string;
  local: boolean;
  limit?: number;
  host?: string;
  destination?: string;
  blocked?: boolean;
};
export function targetAddress(model: Model) {
  return model.local ? undefined : [model.id, model.name, model.destination, model.host];
}
export type Draft = {
  newLang?: string;
  model?: string;
  rows: Cue[];
  review: number[];
  focus: number;
  replace: boolean;
};
export type Settings = {
  model: Model;
  glossary?: string;
  cache?: Cache;
  projectId?: string;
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
export async function translateDraft(settings: Settings, target: string): Promise<Draft> {
  const { model, cues, index, source, whole, progress, signal } = settings;
  const rows = cues.slice();
  const review: number[] = [];
  const ids = cues.flatMap((c, i) => {
    if (!whole && index !== i) return [];
    if (c.locked || !plain(c) || plain(c).length > 1500 || complex(c)) {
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
    let reused = false;
    try {
      const { data, cached } = await part(settings, String(pos), () =>
        api.post<{ lines: { text: string; review: boolean }[] }>(
          '/studio/translate',
          {
            backend: model.id,
            approved_target: targetAddress(model),
            glossary: settings.glossary
              ?.split('\n')
              .map(s => s.split('=').map(term => term.trim()))
              .filter(pair => pair.length === 2 && pair.every(Boolean))
              .slice(0, 80),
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
        )
      );
      reused = cached;
      if (data.lines.length !== group.length) throw Error('missing lines');
      group.forEach((i, j) => {
        const line = data.lines[j];
        if (line.review) {
          review.push(i);
          return;
        }
        const c = cues[i];
        if (mixedScriptWord(line.text)) review.push(i);
        rows[i] = { ...c, text: editDialogue(c.text, wrap(c.text, line.text)) };
      });
      failures = 0;
    } catch (e) {
      // Preserve the original for a rejected batch. Stop on repeated provider errors.
      if (!whole || !isAxiosError(e) || e.response?.status !== 422 || ++failures > 1) throw e;
      review.push(...group);
    }
    progress(Math.round((100 * (pos + group.length)) / ids.length));
    if (!reused && pos + batch < ids.length) await wait(start, 1050, signal);
  }
  return { rows, review, focus: whole ? 0 : index, replace: false };
}
export async function speechDraft(
  settings: Settings,
  path: string,
  audio: number,
  vad: boolean,
  minute: boolean
): Promise<Draft> {
  const { model, cues, index, source, whole, progress, signal } = settings;
  const cue = cues[index];
  const replace = whole || minute;
  const rows: Cue[] = [];
  const language = spokenLanguage(source);
  if (!language) throw Error('language');
  if (!replace && (cue.locked || complex(cue))) throw Error('complex');
  const duration = cue.end - cue.start;
  if (!replace && (duration < 100 || duration > 90000)) throw Error('duration');
  // Give the model context on each side without exceeding the 90 s per-request limit.
  const pad = replace ? 0 : Math.min(2000, Math.floor((90000 - duration) / 2));
  const first = whole ? 0 : Math.max(0, cue.start - pad);
  let end = whole ? 60000 : minute ? first + 60000 : Math.min(86400000, cue.end + pad);
  for (let start = first; start < end; start += 60000) {
    const at = Date.now();
    const last = replace ? Math.min(end, start + 60000) : end;
    const { data, cached } = await part(settings, String(start), () =>
      api.post<{ srt: string; duration: number | null }>(
        '/studio/transcribe',
        {
          backend: model.id,
          approved_target: targetAddress(model),
          path,
          audio,
          language,
          ...(model.word_timestamps && !replace ? { word_timestamps: true } : {}),
          vad,
          start_ms: start,
          end_ms: last,
          include_duration: whole && start === 0,
        },
        { signal, timeout: 300000 }
      )
    );
    if (whole && start === 0) {
      if (!data.duration) throw Error('unknown duration');
      end = data.duration;
    }
    const incoming = segments(data.srt, start, Math.min(end, last));
    const prev = rows.at(-1),
      firstCue = incoming[0];
    if (
      prev &&
      firstCue &&
      prev.end >= firstCue.start - 100 &&
      plain(prev).length > 8 &&
      plain(prev) === plain(firstCue)
    ) {
      prev.end = firstCue.end;
      incoming.shift();
    }
    rows.push(...incoming);
    progress(Math.min(100, Math.round((100 * (last - first)) / (end - first))));
    if (last >= end || end - last < 100) break;
    if (!cached) await wait(at, 4100, signal);
  }
  if (replace) {
    if (!rows.length) throw Error('silent');
    return { rows, review: [], focus: 0, replace };
  }
  // An overlap alone doesn't establish identity. Multiple candidates, a segment
  // straddling a cut or a tiny fragment in a long gap must keep the original.
  const overlap = (row: Cue) => Math.min(row.end, cue.end) - Math.max(row.start, cue.start);
  const matches = rows.filter(row => overlap(row) > 0);
  const match = matches[0];
  const heard = match && normalized(plain(match));
  const neighbour =
    heard &&
    heard !== normalized(cue.text) &&
    [cues[index - 1], cues[index + 1]].some(other => other && normalized(other.text) === heard);
  if (
    matches.length !== 1 ||
    neighbour ||
    !plain(match) ||
    overlap(match) < (match.end - match.start) * 0.8 ||
    overlap(match) < duration * 0.35 ||
    cues.some((other, i) => i !== index && other.start < match.end && other.end > match.start)
  ) {
    return { rows: cues, review: [index], focus: index, replace };
  }
  const text = editDialogue(cue.text, plain(match));
  return {
    rows: cues.map((c, i) => (i === index ? { ...c, text } : c)),
    focus: index,
    review: [],
    replace,
  };
}
