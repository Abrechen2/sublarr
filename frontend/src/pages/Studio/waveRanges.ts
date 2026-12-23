import { snap } from '@/components/editor/waveform/snap';
import type { Cue } from './document';

export function ranges(cues: Cue[], from: number, to: number) {
  const ends: number[] = [];
  return cues
    .map((cue, index) => ({ cue, index }))
    .filter(({ cue }) => cue.end > from && cue.start < to && cue.end > cue.start)
    .sort((a, b) => a.cue.start - b.cue.start)
    .map(({ cue, index }) => {
      const start = Math.max(from, cue.start),
        end = Math.min(to, cue.end);
      const free = ends.findIndex(t => t <= start);
      const lane = free < 0 ? ends.length : free;
      ends[lane] = end;
      return {
        cue,
        index,
        lane,
        left: (100 * (start - from)) / (to - from),
        width: (100 * (end - start)) / (to - from),
      };
    });
}

export type Edge = 'start' | 'end' | 'move';
export function retime(
  cue: Cue,
  edge: Edge,
  delta: number,
  from: number,
  to: number,
  anchors: number[],
  step: number,
  markers?: { speechEdgesMs?: number[]; scenesMs?: number[] }
) {
  const { start, end } = cue;
  if (cue.locked || end <= start) return { start, end };
  const move = edge === 'move';
  if (move && (start < from || end > to)) return { start, end };
  const min = edge === 'end' ? Math.max(start + step, from) : from;
  const max = edge === 'start' ? Math.min(end - step, to) : move ? to - (end - start) : to;
  const base = edge === 'end' ? end : start;
  if (min > max || base < from || base > to || !delta) return { start, end };
  const target = base + delta;
  const near = (v: number) =>
    snap(v, { ...markers, neighborsMs: anchors, keyframesMs: [], minGapMs: 0 });
  const left = near(target);
  const right = move ? near(end + delta) : undefined;
  let value = left.value;
  if (
    right &&
    right.snappedTo !== 'none' &&
    (left.snappedTo === 'none' || Math.abs(right.value - end - delta) < Math.abs(value - target))
  )
    value = right.value - end + start;
  value = Math.max(min, Math.min(max, Math.round(value / step) * step));
  if (move) return { start: value, end: end + value - start };
  return edge === 'start' ? { start: value, end } : { start, end: value };
}
