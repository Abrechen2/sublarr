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
