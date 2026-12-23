import { describe, it, expect } from 'vitest';
import { readDoc, serialize, time, parseTime } from './document';
import { ASS_HEADER } from '@/lib/subtitleUtils';
const source =
  ASS_HEADER +
  'Comment: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,internal\nDialogue: 2,0:00:01.00,0:00:04.25,Default,Test,0,0,0,,{\\i1}One, two\\Nthree{\\i0}\n';
describe('studio files', () => {
  it('keeps comments, margins, tags, line breaks and commas', () => {
    const doc = readDoc(source);
    expect(serialize(doc, 'ass')).toBe(source);
    doc.cues[0].text = doc.cues[0].text.replace('One', 'Eins');
    expect(serialize(doc, 'ass')).toBe(source.replace('One', 'Eins'));
    expect(serialize(doc, 'srt')).toBe('1\n00:00:01,000 --> 00:00:04,250\nEins, two\nthree\n');
  });
  it('keeps attachments after adding a cue', () => {
    const doc = readDoc(source + '[Fonts]\nfontname: a\nabc');
    doc.cues.push({ start: 4000, end: 5000, text: '新しい' });
    expect(serialize(doc, 'ass')).toContain('新しい\n[Fonts]');
  });
  it('roundtrips multiline SRT and rejects partial imports', () => {
    const text = '1\r\n00:00:03,405 --> 00:00:04,005\r\nÄpfel\r\nこんにちは\r\n';
    const doc = readDoc(text);
    expect(serialize(doc, 'srt')).toBe(text);
    expect(readDoc(serialize(doc, 'ass')).cues[0].text).toBe('Äpfel\nこんにちは');
    expect(() => readDoc(text + '\r\nbad')).toThrow();
    doc.cues[0].end = 1;
    expect(() => serialize(doc, 'srt')).toThrow();
  });
  it('handles hour boundaries', () => {
    expect(parseTime(time(3600111))).toBe(3600111);
    expect(() => parseTime('00:60:01,000')).toThrow();
  });
});
