import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { api } from '@/api/core';
import { ConfirmModal } from '@/components/shared/ConfirmModal';

type Client = { id: string; label: string; role: string; expires: number };
type Proposal = {
  id: string;
  owner: string;
  path: string;
  language: string;
  expires: number;
  status: string;
};
type Access = { clients: Client[]; requests: Proposal[] };
const button =
  'rounded-md border border-border px-3 py-2 text-sm hover:bg-elevated disabled:opacity-50';
const date = (t: number) => new Date(t * 1000).toLocaleString();

export function AssistantAccess() {
  const { t } = useTranslation('common');
  const [open, expand] = useState(false);
  const [label, setLabel] = useState('');
  const [role, setRole] = useState('reader');
  const [secret, show] = useState('');
  const [pending, select] = useState<Proposal>();
  const [error, fail] = useState(false);
  const [busy, working] = useState(false);
  const access = useQuery({
    queryKey: ['assistant-access'],
    enabled: open,
    retry: false,
    queryFn: async () => (await api.get<Access>('/assistant-access')).data,
    refetchInterval: open ? 15000 : false,
    gcTime: 0,
  });
  async function download() {
    fail(false);
    try {
      const response = await api.get<Blob>('/assistant-access/download', { responseType: 'blob' });
      const url = URL.createObjectURL(response.data);
      const link = document.createElement('a');
      link.href = url;
      link.download = 'sublarr-mcp.zip';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
    } catch {
      fail(true);
    }
  }
  async function change(path: string, payload: object) {
    if (busy) return;
    working(true);
    fail(false);
    try {
      const response = await api.post('/assistant-access' + path, payload);
      if (response.data.credential) {
        show(response.data.credential);
        setLabel('');
        setRole('reader');
      }
    } catch {
      fail(true);
    } finally {
      select(undefined);
      await access.refetch();
      working(false);
    }
  }
  return (
    <details
      onToggle={e => {
        expand(e.currentTarget.open);
        if (!e.currentTarget.open) {
          show('');
          select(undefined);
        }
      }}
      className="rounded-xl border border-border p-5 bg-surface"
    >
      <summary className="cursor-pointer font-semibold">{t('mcp.title')}</summary>
      <p className="my-3 text-sm text-muted">{t('mcp.intro')}</p>
      {access.isError && <p role="alert">{t('mcp.auth')}</p>}
      {open && !access.isError && access.data && (
        <div className="space-y-4">
          <p className="text-sm">{t('mcp.setup')}</p>
          <button type="button" className={button} onClick={download}>
            {t('mcp.download')}
          </button>
          <form
            onSubmit={e => {
              e.preventDefault();
              void change('', { label, role });
            }}
            className="flex flex-wrap gap-3 items-end"
          >
            <label>
              {t('mcp.label')}
              <input
                className="block rounded bg-elevated p-2"
                required
                maxLength={80}
                value={label}
                onChange={e => setLabel(e.target.value)}
              />
            </label>
            <label>
              {t('mcp.role')}
              <select
                className="block rounded bg-elevated p-2"
                value={role}
                onChange={e => setRole(e.target.value)}
              >
                {['reader', 'reviewer', 'operator'].map(r => (
                  <option value={r} key={r}>
                    {t(`mcp.${r}`)}
                  </option>
                ))}
              </select>
            </label>
            <button className={button} disabled={!label.trim() || !!secret || busy}>
              {t('mcp.create')}
            </button>
          </form>
          <p className="text-sm">{t(`mcp.${role}Hint`)}</p>
          {secret && (
            <div className="p-3 border rounded-lg border-warning">
              <p>{t('mcp.once')}</p>
              <input
                aria-label={t('mcp.secret')}
                autoComplete="off"
                className="my-3 block w-full bg-elevated p-2 font-mono"
                readOnly
                value={secret}
                onFocus={e => e.target.select()}
              />
              <button className={button} onClick={() => show('')}>
                {t('mcp.hide')}
              </button>
            </div>
          )}
          {access.data.clients.map(c => (
            <div
              key={c.id}
              className="flex items-center justify-between flex-wrap gap-2 border-t border-border pt-3"
            >
              <span className="break-all">
                {c.label} · {t(`mcp.${c.role}`)} · {t('mcp.until')} {date(c.expires)}
              </span>
              <button
                className={button}
                disabled={busy}
                onClick={() => void change('/' + c.id + '/revoke', {})}
              >
                {t('mcp.revoke')}
              </button>
            </div>
          ))}
          <div className="flex flex-wrap items-center justify-between">
            <strong>{t('mcp.queue')}</strong>
            <button className={button} onClick={() => void access.refetch()}>
              {t('mcp.refresh')}
            </button>
          </div>
          {!access.data.requests.length && <small>{t('mcp.empty')}</small>}
          {access.data.requests.map(r => (
            <article key={r.id} className="space-y-2 border-t border-border pt-3">
              <strong>
                {access.data?.clients.find(c => c.id === r.owner)?.label ?? t('mcp.status.revoked')}{' '}
                · {t(`mcp.status.${r.status}`, { defaultValue: r.status })}
              </strong>
              <p className="break-all text-sm">
                <bdi>{r.path}</bdi> · {r.language}
              </p>
              {r.status === 'pending' && (
                <>
                  <p className="text-sm text-warning">{t('mcp.warning')}</p>
                  <p>
                    {t('mcp.until')} {date(r.expires)}
                  </p>
                  <div className="flex flex-wrap gap-3">
                    <button
                      className={button}
                      disabled={busy}
                      onClick={() => void change('/' + r.id + '/decision', { action: 'reject' })}
                    >
                      {t('mcp.reject')}
                    </button>
                    <button
                      className={button}
                      disabled={busy || r.expires * 1000 <= access.dataUpdatedAt}
                      onClick={() => select(r)}
                    >
                      {t('mcp.inspect')}
                    </button>
                  </div>
                </>
              )}
            </article>
          ))}
          {error && <p role="alert">{t('mcp.error')}</p>}
          <ConfirmModal
            open={!!pending}
            busy={busy}
            title={t('mcp.confirm')}
            confirmLabel={t('mcp.restore')}
            message={
              <span className="break-words">
                {t('mcp.warning')} <bdi>{pending?.path}</bdi> · {pending?.language}
              </span>
            }
            onConfirm={() =>
              pending &&
              void change('/' + pending.id + '/decision', { action: 'approve', confirm: true })
            }
            onCancel={() => select(undefined)}
          />
        </div>
      )}
    </details>
  );
}
