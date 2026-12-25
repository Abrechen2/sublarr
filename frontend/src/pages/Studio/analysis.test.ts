import { it, expect } from 'vitest';
import { analyze, leftover, joined } from './analysis';
import { findings, type Track } from './workspace';
import { retime } from './waveRanges';
function make(n: number, lang = 'de'): Track {
  return {
    lang,
    id: lang,
    format: 'srt',
    role: 'dialog',
    index: 0,
    doc: {
      newline: '\n',
      cues: Array.from({ length: n }, (_, i) => ({
        id: lang + i,
        start: i * 2000,
        end: i * 2000 + 1600,
        text: 'Heute ist Mittwoch.',
      })),
    },
  };
}
it('detects missing dialogue and ignores extra splits', () => {
  const source = make(6, 'en'),
    target = make(2);
  expect(analyze(target, [], source).missing).toBe(4);
  target.doc.cues[1].end = 12000;
  expect(analyze(target, [], source).missing).toBe(0);
  expect(analyze(source, [], target).missing).toBe(0);
  source.doc.cues[0].text = '{\\pos(20,30)}Hallo';
  expect(analyze(target, [], source).compared).toBe(5);
  target.role = 'forced';
  expect(analyze(target, [], source).checked).toBe(false);
});
it('flags untranslated script across languages except approved lines', () => {
  const source = make(2, 'ar'),
    target = make(2, 'ru');
  for (const t of [source, target]) t.doc.cues.forEach(c => (c.text = 'هل أنت بخير؟'));
  target.doc.cues[0].accepted = true;
  expect(analyze(target, [], source).notices.map(n => n.index)).toEqual([1]);
});
it('finds sustained shifts with linked cues', () => {
  const source = make(4, 'en'),
    target = make(4);
  target.doc.cues.forEach((c, i) => {
    c.start += 600;
    c.end += 600;
    c.from = source.doc.cues[i].id;
  });
  expect(analyze(target, [], source).notices.find(n => n.code === 'shifted')?.delta).toBe(600);
});
it('clips speech gaps, tolerates edges, snaps to scene and voice', () => {
  const track = make(1);
  expect(analyze(track, [], undefined, { speech: [{ start: 0, end: 5000 }] }).uncovered).toEqual([
    { start: 1800, end: 5000 },
  ]);
  for (const markers of [{ scenesMs: [1710] }, { speechEdgesMs: [1710] }])
    expect(retime(track.doc.cues[0], 'end', 100, 0, 5000, [], 1, markers).end).toBe(1710);
});
it('preserves multilingual text and checks German output', () => {
  for (const s of ['Come back tomorrow!', 'Leave me alone!', 'What are you doing?'])
    expect(leftover(s, 'de')).toBe(true);
  expect(joined('AmAnfang war alles gut.')).toBe(true);
  const track = make(1);
  track.doc.cues[0].text = 'Александр\n\nこんにちは';
  expect(findings(track)[0]).toContain('invalid');
});
it('handles long files', () =>
  expect(analyze(make(10000), [], make(10000, 'en')).compared).toBe(10000));
it('compares the matching dialogue instead of a short overlap or a linked sign', () => {
  const source = make(1, 'en'),
    target = make(2);
  const [first, second] = target.doc.cues;
  first.end = 80;
  first.text = 'Nein';
  second.start = 80;
  expect(analyze(target, [], source).notices).toMatchObject([{ code: 'copiedLine', index: 1 }]);
  first.text = '{\\pos(5,5)}Schild';
  first.from = second.from = source.doc.cues[0].id;
  expect(analyze(target, [], source).notices).toMatchObject([{ code: 'copiedLine', index: 1 }]);
});
