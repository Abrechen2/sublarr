import { describe, it, expect } from 'vitest';
import { spokenLanguage, direction, isTag, boundary, countText, decodeFile } from './language';
import { align, linkedTimes, plainExport } from './delivery';
import { initial, current, addTrack, findings } from './workspace';
const cues = [
  { start: 0, end: 1000, text: '{\\pos(8,9)}مرحبا & <i>Привіт</i>' },
  { start: 2000, end: 2500, text: '字幕' },
];
function track(name: string) {
  return initial({ name, audio: [], doc: { newline: '\n', cues } });
}
describe('languages and exports', () => {
  it.each([
    'sr-Latn',
    'sr-Cyrl',
    'hi',
    'zh-Hant-TW',
    'es-419',
    'pt-BR',
    'az-Arab',
    'uk',
    'de-AT',
    'fil',
    'ar',
  ])('preserves %s across track setup', tag => {
    const tr = current(track('Show.' + tag + '.song.ass'));
    expect(tr.lang).toBe(tag);
    expect(tr.role).toBe('song');
  });
  it('keeps script and direction independent from interface language', () => {
    expect(direction('ar-EG')).toBe('rtl');
    expect(direction('az-Arab')).toBe('rtl');
    expect(direction('ar-Latn')).toBe('ltr');
    expect(direction('he', 'ltr')).toBe('ltr');
    expect(current(track('Film.en.hi.srt')).lang).toBe('en');
    expect(isTag('../ar')).toBe(false);
  });
  it('protects grapheme boundaries', () => {
    expect(countText('نَ👩‍💻')).toBe(2);
    expect(boundary('نَعم', 1)).toBe(false);
    expect(boundary('👩‍💻ok', 2)).toBe(false);
  });
  it('reads legacy Cyrillic only with a suitable encoding', () => {
    const data = Uint8Array.of(207, 240, 232, 226, 229, 242).buffer;
    expect(decodeFile(data, 'windows-1251')).toBe('Привет');
    expect(() => decodeFile(data, 'utf-8')).toThrow();
  });
  it('exports plain WebVTT with escaped text and millisecond timing', () => {
    expect(plainExport(cues, 'vtt')).toContain(
      'WEBVTT\n\n1\n00:00:00.000 --> 00:00:01.000\nمرحبا &amp; Привіт'
    );
    expect(plainExport(cues, 'srt')).not.toContain('pos');
    expect(() => plainExport(cues.slice().reverse(), 'vtt')).toThrow();
  });
  it('fits a linear clock, protects locks and refuses reversed points', () => {
    expect(align(cues, 0, 2000, 100, 2300)?.[0].end).toBe(1200);
    const locked = { ...cues[0], locked: true };
    expect(align([locked, cues[1]], 0, 2000, 100, 2300)?.[0]).toBe(locked);
    expect(align(cues, 0, 2000, 2000, 100)).toBeUndefined();
  });
  it('automatically aligns linked tracks only with unambiguous source lines', () => {
    const b = track('film.ru.srt'),
      parent = current(b);
    const child = current(addTrack(b, parent.doc, 'de', true));
    parent.doc.cues[0].start = 100;
    expect(linkedTimes(child, parent)?.[0].start).toBe(100);
    parent.doc.cues[0].text = 'Revised';
    expect(linkedTimes(child, parent)).toBeUndefined();
  });
  it('uses the selected reading profile', () => {
    const tr = current(track('film.de.srt'));
    tr.doc.cues[0].text = '123456789012345';
    expect(findings(tr)[0]).not.toContain('fast');
    expect(findings({ ...tr, profile: 'slow' })[0]).toContain('fast');
  });
});

it.each([
  ['jpn', 'ja'],
  ['deu', 'de'],
  ['GER', 'de'],
  ['zh-Hans', 'zh'],
  ['pt_BR', 'pt'],
  ['ara', 'ar'],
  ['ukr', 'uk'],
  ['und', ''],
  ['mul', ''],
  ['zxx', ''],
  ['', ''],
  ['commentary', ''],
])('resolves audio tag %s without guessing missing speech', (tag, code) => {
  expect(spokenLanguage(tag)).toBe(code);
});
