import { pack } from './archive';
import { unzipSync, strFromU8 } from 'fflate';
import { transferKaraoke } from './effects';
import { describe, expect, it } from 'vitest';
import { initial, current, addTrack, findings, replaceInTrack, splitLine } from './workspace';
import { karaoke, syllables } from './effects';
import { serialize, readDoc } from './document';
const cue = { start: 100, end: 2100, text: '{\\pos(100,50)}What are you doing?' };
function example() {
  return initial({
    name: 'Test.en.ass',
    audio: [],
    doc: {
      newline: '\n',
      cues: [cue, { ...cue, start: 2000, end: 3200, text: 'What are you doing?', locked: true }],
    },
  });
}
describe('Studio editing', () => {
  it('flags mixed words without rejecting multilingual dialogue', () => {
    const track = current(example());
    for (const text of ['يקסם', 'Привiт']) {
      track.doc.cues[0].text = text;
      expect(findings(track)[0]).toContain('mixedScript');
    }
    for (const text of ['العربية שלום', '日本語とカナ', 'Привіт Anna', 'مَرْحَبًا']) {
      track.doc.cues[0].text = text;
      expect(findings(track)[0]).not.toContain('mixedScript');
    }
  });
  it('isolates translations and reports source drift', () => {
    const book = example(),
      source = current(book);
    const target = current(addTrack(book, source.doc, 'de', true));
    expect(target.doc.cues[0].id).not.toEqual(source.doc.cues[0].id);
    expect(findings(target, source)[0]).toContain('english');
    source.doc.cues[0].text = 'Revised';
    expect(findings(target, source)[0]).toContain('changed');
    expect(target.doc.cues[0].text).toBe(cue.text);
  });
  it('keeps metadata and respects locks and exclusions', () => {
    const tr = current(example());
    const result = replaceInTrack(tr, 'What', 'Was', []);
    expect(result[0].text).toBe('{\\pos(100,50)}Was are you doing?');
    expect(result[1]).toBe(tr.doc.cues[1]);
    expect(replaceInTrack(tr, 'What', 'Was', [0])).toEqual(tr.doc.cues);
  });
  it('splits static positions but never locked or animated lines', () => {
    const parts = splitLine(cue, 4, 750)!;
    expect(parts[0].end).toBe(750);
    expect(parts[1].text).toBe('{\\pos(100,50)}are you doing?');
    expect(splitLine({ ...cue, locked: true }, 4, 750)).toBeUndefined();
    expect(splitLine({ ...cue, text: '{\\move(1,2,3,4)}some text' }, 4, 750)).toBeUndefined();
    expect(readDoc(serialize({ newline: '\n', cues: parts }, 'ass')).cues.map(c => c.text)).toEqual(
      parts.map(c => c.text)
    );
  });
  it('checks karaoke length and preserves placement', () => {
    const words = syllables(cue);
    expect(karaoke(cue, words)).toContain('{\\pos(100,50)}{\\kf');
    expect(() => karaoke(cue, [{ ...words[0], time: 201 }])).toThrow();
  });
});
it('archives duplicate tracks separately without a path', () => {
  const tr = current(example());
  const files = unzipSync(pack([tr, tr]));
  expect(Object.keys(files)).toEqual(['01.en.dialog.srt', '02.en.dialog.srt']);
  expect(strFromU8(files['02.en.dialog.srt'])).toContain('What are you');
});
it('transfers durations without overwriting target lyrics', () => {
  const source = { ...cue, text: '{\\k20}yes {\\kf45}indeed' };
  expect(transferKaraoke(source, { ...cue, text: 'ja genau' })).toBe('{\\k20}ja {\\kf45}genau');
  expect(() => transferKaraoke(source, { ...cue, text: 'nein' })).toThrow();
});
