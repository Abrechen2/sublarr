import { describe, it, expect } from 'vitest';
import { readDoc, serialize } from './document';
import { styleText, geometry, placement, positionText, resetPosition, preset } from './placement';
import { ASS_HEADER } from '@/lib/subtitleUtils';
const g = geometry();
const cue = (text: string) => ({ text, start: 1000, end: 3000 });
describe('studio placement', () => {
  it('uses the script resolution, style and event margins', () => {
    const doc = readDoc(
      ASS_HEADER.replace('1,2,2,2,10,10,10,1', '1,2,2,9,10,20,30,1') +
        'Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,41,0,,こんにちは'
    );
    const layout = geometry(doc.ass);
    expect([layout.w, layout.h]).toEqual([1280, 720]);
    expect(placement(layout, doc.cues[0], 250).point).toEqual({ x: 1239, y: 30 });
    expect(geometry([])).toMatchObject({ w: 384, h: 288 });
    expect(geometry(['[Script Info]', 'PlayResY: 480'])).toMatchObject({ w: 640, h: 480 });
  });
  it('replaces only the existing coordinate pair', () => {
    const line = cue('{\\i1\\an8\\pos(125.5, 58)\\bord3}A, B{\\i0}');
    const p = placement(g, line, 2000);
    expect(p.align).toBe(8);
    const next = positionText(line.text, p, { x: 480, y: 50 });
    expect(next).toBe('{\\i1\\an8\\pos(480,50)\\bord3}A, B{\\i0}');
    expect(resetPosition(next)).toBe('{\\i1\\bord3}A, B{\\i0}');
  });
  it('moves an animated sign while preserving path and duration', () => {
    const line = cue('{\\move(100,50,300,150,500,1500)}A');
    const p = placement(g, line, 2000);
    expect(p.point).toEqual({ x: 200, y: 100 });
    expect(positionText(line.text, p, { x: 240, y: 75 })).toBe(
      '{\\move(140,25,340,125,500,1500)}A'
    );
    expect(placement(g, line, 1000).point).toEqual({ x: 100, y: 50 });
    expect(placement(g, line, 3000).point).toEqual({ x: 300, y: 150 });
  });
  it.each([
    '{\\pos(1,2)\\move(3,4,5,6)}',
    '{\\pos(1,2)',
    '{\\pos(,1)}',
    '{\\p1}m 0 0',
    '{\\t(\\pos(4,5))}',
  ])('protects unsafe overrides %s', text => {
    const p = placement(g, cue(text), 0);
    expect(p.unsafe).toBe(true);
    expect(positionText(text, p, { x: 4, y: 3 })).toBe(text);
  });
  it('keeps new positions out of SRT and round trips all nine anchors', () => {
    for (let align = 1; align <= 9; align++) {
      const point = preset(g, align);
      const text = positionText('Text', placement(g, cue('Text'), 1000), point, align);
      const doc = { cues: [{ ...cue(text), positioned: true }], newline: '\n' };
      expect(serialize(doc, 'srt')).not.toContain('\\pos');
      const parsed = readDoc(serialize(doc, 'ass'));
      expect(placement(g, parsed.cues[0], 1000)).toMatchObject({ align, point });
    }
  });
});

it('uses BGR overrides and preserves placement, outline, italics and line breaks', () => {
  const text = '{\\pos(100,20)\\i1\\bord2}A\nB';
  const styled = styleText(styleText(text, { size: 35 }), { color: '#ff8800' });
  expect(styled).toContain('\\1c&H0088FF&');
  expect(placement(g, cue(styled), 0)).toMatchObject({
    color: '#ff8800',
    size: 35,
    point: { x: 100, y: 20 },
  });
  expect(styleText(styled, 'reset')).toBe(text);
  expect(styleText(styled, { size: 25 })).not.toContain('fs35');
});
it('leaves mixed formatting untouched', () => {
  for (const s of ['{\\t(\\fs70)}text', 'white{\\c&HFFFF00&}blue', '{\\fs12\\fs14}word']) {
    expect(styleText(s, { size: 33 })).toBe(s);
  }
});
