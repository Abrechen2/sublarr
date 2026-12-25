import { it, expect, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { render, screen, fireEvent } from '@testing-library/react';
import Studio from './index';
import { getSeriesDetail } from '@/api/library';
import { getSubtitleContent } from '@/api/system/tools';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/hooks/useApi', () => ({ useConfig: () => ({ data: { studio_enabled: true } }) }));
vi.mock('@/hooks/useLibraryApi', () => ({
  useLibrary: () => ({
    data: {
      series: ['A', 'B'].map(instance => ({ id: 7, title: instance, year: 2026, instance })),
      movies: [],
    },
  }),
}));
vi.mock('@/api/library', () => ({
  getSeriesDetail: vi.fn(async (_: number, instance: string) => ({
    episodes: Array.from({ length: 1000 }, (_, id) => ({
      id,
      episode: id,
      season: 1,
      title: instance + ' episode ' + id,
      has_file: true,
    })),
  })),
}));
vi.mock('@/api/system/tools', () => ({
  getSubtitleContent: vi.fn(async () => ({ content: '1\n00:00:00,000 --> 00:00:02,000\nHello\n' })),
}));
vi.mock('./Recent', () => ({ Recent: () => null }));
vi.mock('./Editor', () => ({
  default: ({ close }: { close: () => void }) => <button onClick={close}>Close</button>,
}));
function setup(path?: string) {
  const client = new QueryClient();
  render(
    <MemoryRouter
      initialEntries={[{ pathname: '/studio', state: path ? { studio: { path } } : null }]}
    >
      <QueryClientProvider client={client}>
        <Studio />
      </QueryClientProvider>
    </MemoryRouter>
  );
}
it('limits rendered episodes and isolates matching IDs across instances', async () => {
  setup();
  fireEvent.click(screen.getByText('A'));
  await screen.findByText('A episode 59');
  expect(screen.queryByText('A episode 60')).toBeNull();
  fireEvent.click(screen.getByText('studio.moreAnalysis'));
  expect(screen.getByText('A episode 60')).toBeInTheDocument();
  fireEvent.click(screen.getByText('B'));
  await screen.findByText('B episode 59');
  expect(screen.queryByText('B episode 60')).toBeNull();
  fireEvent.click(screen.getByText('A'));
  await screen.findByText('A episode 59');
  expect(getSeriesDetail).toHaveBeenCalledTimes(2);
});
it('does not reopen the deep link when the translation function changes', async () => {
  setup('/a.srt');
  fireEvent.click(await screen.findByText('Close'));
  expect(screen.getByText('studio.select')).toBeInTheDocument();
  expect(getSubtitleContent).toHaveBeenCalledTimes(1);
});
