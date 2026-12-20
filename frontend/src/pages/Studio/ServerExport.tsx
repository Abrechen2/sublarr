import { isTag } from './language';
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { api } from '@/api/core';
import type { Track } from './workspace';
import { serialize } from './document';

type Receipt = { receipt: string; name: string };
export function ServerExport({ video, track }: { video: string; track: Track }) {
  const { t } = useTranslation('common');
  const [busy, setBusy] = useState(false);
  const [last, setLast] = useState<Receipt>();
  const [message, setMessage] = useState('');
  const { lang, format, role, doc } = track;
  async function run(undo = false) {
    const payload = { path: video, start_ms: 0, lang, format, role };
    setBusy(true);
    setMessage('');
    try {
      if (undo && last) {
        if (!confirm(t('studio.serverRevert') + '\n' + last.name)) return;
        await api.post('/studio/export', { ...payload, operation: 'undo', receipt: last.receipt });
        setLast(undefined);
        setMessage(t('studio.serverUndone'));
        return;
      }
      const content = serialize(doc, format);
      if (
        format === 'srt' &&
        (doc.ass || doc.cues.some(c => c.positioned)) &&
        !confirm(t('studio.loss'))
      )
        return;
      const {
        data: { version, exists, name },
      } = await api.post('/studio/export', { ...payload, operation: 'inspect' });
      if (!confirm((exists ? t('studio.serverReplace') : t('studio.serverNew')) + '\n' + name))
        return;
      const { data } = await api.post<Receipt>('/studio/export', {
        ...payload,
        operation: 'save',
        content,
        replace: exists,
        version,
      });
      setLast(data);
      setMessage(t('studio.serverDone') + ' · ' + data.name);
    } catch {
      setMessage(t('studio.serverError'));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button disabled={busy || !isTag(lang)} onClick={() => run()}>
        {t('studio.serverSave')}
      </button>
      {last && (
        <button disabled={busy} onClick={() => run(true)}>
          {t('studio.serverUndo')}
        </button>
      )}
      {message && <small role="status">{message}</small>}
    </>
  );
}
