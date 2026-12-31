import { expect, it, vi } from 'vitest';
import { toast } from '@/components/shared/Toast';
import i18n from '@/i18n';
import { api } from './core';

vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }));

it.each([
  ['de', 'restore_paused', 503, 'wiederhergestellt'],
  ['en', 'restore_busy', 409, 'active writes'],
] as const)(
  'explains blocked writes in %s without polling toasts',
  async (language, code, status, message) => {
    await i18n.changeLanguage(language);
    vi.mocked(toast).mockClear();
    for (const method of ['GET', 'POST']) {
      await expect(
        api.request({
          url: '/config',
          method,
          adapter: config => Promise.reject({ config, response: { status, data: { code } } }),
        })
      ).rejects.toMatchObject({ response: { status } });
    }
    expect(toast).toHaveBeenCalledTimes(1);
    expect(toast).toHaveBeenCalledWith(expect.stringContaining(message), 'info');
  }
);

it('remembers a restore_paused answer so the page can say so and reload later', async () => {
  const { clearRestorePaused, useRestorePaused } = await import('@/lib/restorePause');
  const { renderHook } = await import('@testing-library/react');
  clearRestorePaused();
  const { result } = renderHook(() => useRestorePaused());
  expect(result.current).toBe(false);
  await expect(
    api.request({
      url: '/health',
      method: 'GET',
      adapter: config =>
        Promise.reject({ config, response: { status: 503, data: { code: 'restore_paused' } } }),
    })
  ).rejects.toBeDefined();
  await vi.waitFor(() => expect(result.current).toBe(true));
  clearRestorePaused();
});

it('a busy refusal of a restore does not claim the database is paused', async () => {
  const { clearRestorePaused, useRestorePaused } = await import('@/lib/restorePause');
  const { renderHook } = await import('@testing-library/react');
  clearRestorePaused();
  const { result } = renderHook(() => useRestorePaused());
  await expect(
    api.request({
      url: '/database/restore',
      method: 'POST',
      adapter: config =>
        Promise.reject({ config, response: { status: 409, data: { code: 'restore_busy' } } }),
    })
  ).rejects.toBeDefined();
  expect(result.current).toBe(false);
});
