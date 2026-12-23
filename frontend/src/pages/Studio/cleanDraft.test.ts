import { describe, it, expect } from 'vitest';
import { cleanDraft } from './cleanDraft';
import { readDoc } from './document';
const rows = () =>
  readDoc('1\n00:00:00,000 --> 00:00:02,050\nHello\n\n2\n00:00:02,000 --> 00:00:04,000\nWorld\n')
    .cues;
describe('one-off Studio cleanup', () => {
  it('previews timing and text without writing the original', () => {
    const cues = rows();
    cues[0].text = '日本語  ';
    const result = cleanDraft(cues, true, true);
    expect(result.changes).toEqual([0]);
    expect(result.rows[0]).toMatchObject({ text: '日本語', end: 2000 });
    expect(cues[0]).toMatchObject({ text: '日本語  ', end: 2050 });
    expect(cleanDraft(result.rows, true, true).changes).toEqual([]);
  });
  it('skips locked cues and styled lines', () => {
    const cues = rows();
    cues[0].locked = true;
    expect(cleanDraft(cues, true, true).changes).toEqual([]);
    cues[0].locked = false;
    cues[0].text = '{\\pos(20,40)}Text ';
    expect(cleanDraft(cues, true, true).changes).toEqual([]);
  });
});
