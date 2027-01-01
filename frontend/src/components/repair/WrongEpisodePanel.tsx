/**
 * Saved subtitles of another episode (e.g. season 1's twelfth on S02E12).
 *
 * Downloads from before the episode gate are never revisited by a search, so
 * this lists those whose winning release names another episode and can send
 * them back: blocked for that video only, moved to the named episode or the trash,
 * searched again. Listing is free; nothing is downloaded until the search runs.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery } from '@tanstack/react-query';
import { RotateCcw, SearchX } from 'lucide-react';
import {
  requeueWrongEpisodes,
  scanWrongEpisodes,
  type WrongEpisodeFinding,
} from '@/api/system/repair';
import { ConfirmModal } from '@/components/shared/ConfirmModal';

export function WrongEpisodePanel({ language }: { language: string }) {
  const { t } = useTranslation('common');
  const [confirming, setConfirming] = useState(false);
  const [unticked, setUnticked] = useState<Set<string>>(new Set());

  const {
    data: scan,
    isFetching: scanning,
    isError: scanFailed,
    refetch,
  } = useQuery({
    queryKey: ['repair-wrong-episodes', language],
    queryFn: () => scanWrongEpisodes(language || undefined),
    enabled: false,
  });

  // A converted file that was not opted in cannot be picked at all; a converted or unverified
  // one is ticked only by a deliberate choice.
  const blocked = (f: WrongEpisodeFinding) => !!f.format_changed && !f.converted
  const optIn = (f: WrongEpisodeFinding) => !!f.format_changed || !!f.unverified
  const ticked = (f: WrongEpisodeFinding) =>
    !blocked(f) && (optIn(f) ? unticked.has(f.sidecar) : !unticked.has(f.sidecar))
  const selected = (scan?.findings ?? []).filter(ticked);
  const picked = selected.map(f => f.sidecar);

  const requeue = useMutation({
    mutationFn: () => {
      // Older servers omit the digest. A new scan binds each selection to its bytes.
      if (selected.every(f => f.sidecar_sha === undefined)) {
        return requeueWrongEpisodes(language || undefined, picked);
      }
      const hashes = Object.fromEntries(selected.map(f => [f.sidecar, f.sidecar_sha ?? '']));
      return requeueWrongEpisodes(language || undefined, picked, hashes);
    },
  });
  const resetRequeue = requeue.reset;

  // The done state belongs to the scan it acted on: another language, or a
  // new scan, can be requeued again (VM 191: the button stayed disabled).
  useEffect(() => {
    setConfirming(false);
    resetRequeue();
    setUnticked(new Set());
  }, [language, resetRequeue]);

  const toggle = (sidecar: string) =>
    setUnticked(prev => {
      const next = new Set(prev);
      if (!next.delete(sidecar)) next.add(sidecar);
      return next;
    });

  const rescan = () => {
    setConfirming(false);
    resetRequeue();
    setUnticked(new Set());
    void refetch();
  };

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <SearchX size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">
            {t('repair.wrong_episode.title')}
          </h3>
          <details className="text-xs text-muted mt-1">
            <summary className="cursor-pointer">{t('studio.roleDetails')}</summary>
            <p className="text-xs text-muted mt-1">{t('repair.wrong_episode.intro')}</p>
          </details>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <button
          onClick={rescan}
          disabled={scanning || requeue.isPending}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {scanning ? t('repair.scanning') : t('repair.wrong_episode.scan')}
        </button>
        <button
          onClick={() => setConfirming(true)}
          disabled={scanning || scanFailed || picked.length === 0 || requeue.isPending || requeue.isSuccess}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
        >
          <RotateCcw size={13} />
          {t('repair.wrong_episode.requeue', { count: picked.length })}
        </button>
      </div>

      {scanFailed && <p role="alert" className="text-[11px] text-error">{t('repair.check_failed')}</p>}
      {requeue.isSuccess && (
        <p className="text-[11px] text-success">{t('repair.wrong_episode.requeued')}</p>
      )}
      {requeue.isError && (
        <p className="text-[11px] text-error">{t('repair.wrong_episode.requeue_failed')}</p>
      )}

      {scan && !scanFailed && !scanning && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-1.5">
          {scan.count === 0 ? (
            <p className="text-muted">{t('repair.wrong_episode.none')}</p>
          ) : (
            <>
              <p className="text-muted">{t('repair.wrong_episode.found', { count: scan.count })}</p>
              <ul className="space-y-1 max-h-64 overflow-y-auto">
                {scan.findings.map(f => (
                  <li key={f.sidecar} className="break-all">
                    <label className="flex items-start gap-2">
                      <input
                        type="checkbox"
                        className="mt-0.5"
                        disabled={blocked(f)}
                        checked={ticked(f)}
                        onChange={() => toggle(f.sidecar)}
                        aria-label={f.sidecar.split('/').pop()}
                      />
                      <span>
                        <span className="text-foreground">{f.sidecar.split('/').pop()}</span>
                        <span className="text-muted">
                          {' '}
                          — {f.provider}: {f.release}
                          {f.format_changed && (
                            <span className="block text-warning">
                              {f.converted ? t('studio.convertedOptIn') : t('studio.converted')}
                            </span>
                          )}
                          {f.unverified && (
                            <span className="block text-warning">
                              {t(
                                f.unverified_reason === 'numbering'
                                  ? 'repair.wrong_episode.unverified_numbering'
                                  : 'repair.wrong_episode.unverified',
                              )}
                            </span>
                          )}
                        </span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      <ConfirmModal
        open={confirming && !scanFailed && !scanning && picked.length > 0}
        title={t('repair.wrong_episode.confirm_title')}
        message={t('repair.wrong_episode.confirm_message', { count: picked.length })}
        confirmLabel={t('repair.wrong_episode.confirm_button')}
        onConfirm={() => {
          setConfirming(false);
          requeue.mutate();
        }}
        onCancel={() => setConfirming(false)}
      />
    </div>
  );
}
