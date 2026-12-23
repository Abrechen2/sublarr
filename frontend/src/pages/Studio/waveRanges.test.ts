import { describe, it, expect } from 'vitest';
import { ranges, retime } from './waveRanges';

const cue = { start: 2000, end: 3200, text: 'Subtitle' };
describe('Studio timeline', () => {
  it('clips to the window and preserves original indices in parallel lanes', () => {
    const rows = ranges(
      [
        cue,
        { ...cue, start: 500, end: 2200 },
        { ...cue, start: 3200, end: 6500 },
        { ...cue, start: 4000, end: 4200 },
      ],
      1000,
      4000
    );
    expect(rows.map(r => [r.index, r.lane, r.left, r.width])).toEqual([
      [1, 0, 0, 40],
      [0, 1, 100 / 3, 40],
      [2, 0, 220 / 3, 80 / 3],
    ]);
  });
  it('does not show lines touching the outside of the window', () => {
    expect(ranges([cue], 3200, 3500)).toEqual([]);
    expect(ranges([cue], 0, 2000)).toEqual([]);
  });
  it('never changes locked cues or moves partial cues', () => {
    expect(retime({ ...cue, locked: true }, 'end', 300, 0, 5000, [], 1)).toEqual({
      start: 2000,
      end: 3200,
    });
    expect(retime(cue, 'move', -900, 2100, 4500, [], 1)).toEqual({ start: 2000, end: 3200 });
  });
  it('snaps either boundary without changing duration during moves', () => {
    expect(retime(cue, 'move', 750, 0, 5000, [4000], 1)).toEqual({ start: 2800, end: 4000 });
    expect(retime(cue, 'end', 752, 0, 5000, [4000], 1).end).toBe(4000);
    expect(retime(cue, 'end', 752, 0, 5000, [], 10).end).toBe(3950);
  });
  it('keeps positive duration and stays within the scene', () => {
    expect(retime(cue, 'start', 4000, 0, 5000, [], 10).start).toBe(3190);
    expect(retime(cue, 'move', 4000, 0, 5000, [], 1)).toEqual({ start: 3800, end: 5000 });
  });
});
