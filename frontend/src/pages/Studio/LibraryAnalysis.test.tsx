import { it, expect, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import LibraryAnalysis from './LibraryAnalysis';
import { getSubtitleContent } from '@/api/system/tools';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/hooks/useApi', () => ({ useConfig: () => ({ data: { studio_enabled: true } }) }));
vi.mock('@/hooks/useLibraryApi', () => ({
  useLibrary: () => ({
    isError: true,
    data: {
      series: Array.from({ length: 41 }, (_, id) => ({ title: 'Title ' + id, year: 2026, id })),
      movies: [],
    },
  }),
}));
vi.mock('@/api/library', () => ({
  getSeriesDetail: async () => ({
    episodes: [1, 2].map(id => ({
      id,
      episode: id,
      season: 1,
      title: 'Episode ' + id,
      has_file: true,
      file_path: id + '.mkv',
    })),
  }),
  listSeriesSubtitles: async () => ({
    subtitles: {
      1: [{ path: '1.de.srt', language: 'de' }],
      2: [{ path: '2.de.srt', language: 'de' }],
    },
  }),
}));
vi.mock('@/api/system/tools', () => ({ getSubtitleContent: vi.fn() }));
async function setup() {
  const client = new QueryClient();
  render(
    <MemoryRouter>
      <QueryClientProvider client={client}>
        <LibraryAnalysis />
      </QueryClientProvider>
    </MemoryRouter>
  );
  expect(screen.getByRole('alert')).toBeInTheDocument();
  expect(screen.queryByText(/Title 40 /)).toBeNull();
  fireEvent.click(screen.getByText('studio.moreAnalysis'));
  fireEvent.click(screen.getByText(/Title 40 /));
  await screen.findByText(/Episode 2/);
  return client;
}
it('keeps the selected episode across a refresh and tolerates its removal', async () => {
  const client = await setup();
  const scope = screen.getByLabelText('studio.scope');
  fireEvent.change(scope, { target: { value: 'e2' } });
  expect(screen.getAllByText('2.de.srt')).toHaveLength(2);
  const query = client
    .getQueryCache()
    .getAll()
    .find(q => q.state.data !== undefined)!;
  const data = query.state.data as unknown[];
  client.setQueryData(query.queryKey, [data[1]]);
  await waitFor(() => expect(screen.queryByText(/Episode 1/)).toBeNull());
  expect(scope).toHaveValue('e2');
  client.setQueryData(query.queryKey, []);
  await waitFor(() => expect(scope).toHaveValue(''));
  expect(screen.queryByLabelText('studio.qaTarget')).toBeNull();
});
it('aborts an in-flight season scan and never requests the next file', async () => {
  await setup();
  let request: AbortSignal | undefined;
  vi.mocked(getSubtitleContent).mockImplementationOnce(
    (_, signal) =>
      new Promise((_, reject) => {
        request = signal;
        signal?.addEventListener('abort', () => reject(Error('aborted')));
      })
  );
  fireEvent.change(screen.getByLabelText('studio.scope'), { target: { value: 's1' } });
  fireEvent.change(screen.getByLabelText('studio.qaTarget'), { target: { value: 'de' } });
  fireEvent.click(screen.getByText('studio.runAnalysis'));
  fireEvent.click(screen.getByText('studio.stopScan'));
  expect(request?.aborted).toBe(true);
  await waitFor(() => expect(screen.queryByText('studio.stopScan')).toBeNull());
  expect(getSubtitleContent).toHaveBeenCalledTimes(1);
});
