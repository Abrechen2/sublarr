import { it, expect } from 'vitest';
import { dialogue, editDialogue } from './document';

it('separates coordinates, even after leading whitespace and other formatting', () => {
  const line = ' {\\an7}{\\pos(23,45)}Hallo {\\i1}Welt{\\i0}';
  expect(dialogue(line)).toBe(' Hallo Welt');
  expect(editDialogue(line, ' Guten Tag Welt')).toBe(
    ' {\\an7}{\\pos(23,45)}Guten Tag {\\i1}Welt{\\i0}'
  );
});
it('keeps position on replace, delete and retype', () => {
  const tag = '{\\pos(15,35)}';
  expect(editDialogue(tag + 'Hallo', 'Hallo!')).toBe(tag + 'Hallo!');
  expect(editDialogue(editDialogue(tag + 'Hallo', ''), 'Ja')).toBe(tag + 'Ja');
  expect(editDialogue('<i>abc</i>', '🎵')).toBe('<i>🎵</i>');
  expect(editDialogue('A{\\i1}B', '🎵')).toBe('{\\i1}🎵');
});
