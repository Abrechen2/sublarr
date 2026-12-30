import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import Editor from './Editor';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('./storage', () => ({ save: async () => 1 }));
vi.mock('@/hooks/system/core', () => ({ useSupportedLanguages: () => ({ data: [] }) }));

function setup() {
  const cues = [
    { start: 100, end: 2100, text: 'One long line' },
    { start: 2200, end: 4200, text: 'One more' },
    { start: 4300, end: 6300, text: 'One locked', locked: true },
  ];
  const project = { name: 'Sample.en.srt', audio: [], doc: { cues, newline: '\n' } };
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Editor project={project} close={vi.fn()} />
    </QueryClientProvider>
  );
  return screen.getByRole<HTMLTextAreaElement>('textbox', { name: 'studio.text' });
}

it('splits at the cursor and keeps the selected line in sync with undo, redo and navigation', () => {
  const input = setup();
  input.setSelectionRange(3, 3);
  fireEvent.click(screen.getByText('studio.split'));
  expect(input).toHaveValue('long line');
  fireEvent.click(screen.getByText('studio.undo'));
  expect(input).toHaveValue('One long line');
  fireEvent.click(screen.getByText('studio.redo'));
  expect(input).toHaveValue('long line');
  fireEvent.keyDown(input, { altKey: true, key: 'ArrowUp' });
  expect(input).toHaveValue('One');
  fireEvent.click(screen.getByText('studio.join'));
  expect(input).toHaveValue('One\nlong line');
});

it('respects exclusions and locks when replacing text and shifting times', () => {
  const input = setup();
  const summary = screen.getByText('studio.batch');
  fireEvent.click(summary);
  const batch = within(summary.closest('details')!);
  fireEvent.change(batch.getByPlaceholderText('studio.find'), { target: { value: 'One' } });
  fireEvent.change(batch.getByPlaceholderText('studio.replace'), { target: { value: 'Two' } });
  const matches = batch.getAllByRole('checkbox');
  expect(matches).toHaveLength(2);
  fireEvent.click(matches[1]);
  fireEvent.click(batch.getByText('studio.applyDraft'));
  expect(input).toHaveValue('Two long line');
  const shift = batch.getByLabelText('studio.shift');
  fireEvent.change(shift, { target: { value: '-101' } });
  expect(batch.getByText('studio.shift')).toBeDisabled();
  fireEvent.change(shift, { target: { value: '100' } });
  fireEvent.click(batch.getByText('studio.shift'));
  const start = screen.getByLabelText(/studio.start/);
  expect(start).toHaveValue(200);
  fireEvent.keyDown(input, { altKey: true, key: 'ArrowDown' });
  expect(input).toHaveValue('One more');
  expect(start).toHaveValue(2300);
  fireEvent.keyDown(input, { altKey: true, key: 'ArrowDown' });
  expect(input).toHaveValue('One locked');
  expect(input).toBeDisabled();
  expect(start).toHaveValue(4300);
});

it('resets batch inputs on track changes but keeps the raw editor open on the linked line', () => {
  const input = setup();
  fireEvent.click(screen.getByText('studio.tags'));
  fireEvent.click(screen.getByText('studio.batch'));
  fireEvent.change(screen.getByLabelText('studio.shift'), { target: { value: '500' } });
  fireEvent.click(screen.getByText('studio.tool_tracks'));
  fireEvent.click(screen.getByText('studio.clone'));
  expect(screen.getByLabelText('studio.shift')).toHaveValue(0);
  fireEvent.keyDown(input, { altKey: true, key: 'ArrowDown' });
  fireEvent.change(input, { target: { value: 'Translation' } });
  expect(screen.getByLabelText('studio.rawLine')).toHaveValue('Translation');
  fireEvent.change(screen.getByLabelText('studio.track'), { target: { value: '0' } });
  expect(input).toHaveValue('One more');
  expect(screen.getByLabelText('studio.rawLine')).toHaveValue('One more');
});
