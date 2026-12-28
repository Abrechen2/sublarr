import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi, it, expect } from 'vitest';
import { api } from '@/api/core';
import { Assistant } from './Assistant';

vi.mock('@/api/core', () => ({ api: { get: vi.fn(), post: vi.fn() } }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

function openAssistant(enabled = true) {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true;
  };
  HTMLDialogElement.prototype.close = function () {
    this.open = false;
  };
  const cues = [{ start: 3100, end: 4800, text: 'Example' }];
  vi.mocked(api.get).mockResolvedValueOnce({
    data: {
      whisper_enabled: enabled,
      speech: enabled ? [{ id: 'local:tiny', name: 'Tiny', local: true }] : [],
      translation: [],
    },
  });
  vi.mocked(api.post).mockResolvedValueOnce({
    data: { audio_languages: ['ja', 'de', ''], version: '1' },
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Assistant
        initialSpeech
        projectId="sample"
        glossary=""
        lang="en"
        index={0}
        cues={cues}
        audio={1}
        project={{ name: 'test', video: 'movie', doc: { newline: '\n', cues }, audio: [] }}
        apply={vi.fn()}
        close={vi.fn()}
      />
    </QueryClientProvider>
  );
}

it('follows movie audio selection and requires an explicit override when changing language', async () => {
  openAssistant();
  const spoken = await screen.findByLabelText('studio.spoken');
  expect(spoken).toHaveValue('de');
  const track = screen.getByLabelText('studio.audio');
  const submit = screen.getByText('studio.generate');
  fireEvent.change(track, { target: { value: '0' } });
  expect(spoken).toHaveValue('ja');
  fireEvent.change(spoken, { target: { value: 'en' } });
  expect(submit).toBeDisabled();
  fireEvent.click(screen.getByLabelText('studio.confirmAudioLanguage'));
  expect(submit).toBeEnabled();
  fireEvent.change(track, { target: { value: '2' } });
  expect(spoken).toHaveValue('');
  expect(submit).toBeDisabled();
  fireEvent.change(spoken, { target: { value: 'ar' } });
  expect(submit).toBeEnabled();
});

it('explains why speech is disabled', async () => {
  openAssistant(false);
  expect(await screen.findByText('studio.speechDisabled')).toBeVisible();
  expect(screen.getByText('studio.generate')).toBeDisabled();
});
