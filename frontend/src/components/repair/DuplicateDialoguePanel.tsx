/**
 * Episodes of one series whose subtitles hold the very same dialogue.
 *
 * Two episodes never share their dialogue, so one file of each group belongs to
 * another episode. When the release names settle which one, it is pre-selected;
 * otherwise the group is marked undecided and the user ticks the file to send
 * back. Listing is free; the files go to the subtitle trash (restorable) and the
 * episode is searched again.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Copy, RotateCcw } from 'lucide-react';
import { requeueDuplicateDialogue, scanDuplicateDialogue } from '@/api/system/repair';

const SHOWN = 25;

export function DuplicateDialoguePanel({ language }: { language: string }) {
  const { t } = useTranslation('common');
  const [picked, setPicked] = useState<Set<string>>(new Set());

  const {
    data: scan,
    isFetching: scanning,
    refetch,
  } = useQuery({
    queryKey: ['repair-duplicate-dialogue', language],
    queryFn: () => scanDuplicateDialogue(language || undefined),
    enabled: false,
  });

  const requeue = useMutation({
    mutationFn: (paths: string[]) => requeueDuplicateDialogue(paths),
  });
  const resetRequeue = requeue.reset;

  useEffect(() => {
    resetRequeue();
  }, [language, resetRequeue]);

  // The suggestions of decided groups start selected; an undecided group is the user's pick.
  useEffect(() => {
    setPicked(
      new Set(
        (scan?.groups ?? [])
          .filter(g => !g.undecided)
          .flatMap(g => g.members.filter(m => m.flagged).map(m => m.sidecar)),
      ),
    );
  }, [scan]);

  const toggle = (path: string) =>
    setPicked(prev => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });

  const rescan = () => {
    resetRequeue();
    void refetch();
  };

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <Copy size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">{t('repair.duplicate_dialogue.title')}</h3>
          <p className="text-xs text-muted mt-1">{t('repair.duplicate_dialogue.intro')}</p>
        </div>
      </div>

      <div className="flex items-center gap-2">
        <button
          onClick={rescan}
          disabled={scanning}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {scanning ? t('repair.scanning') : t('repair.duplicate_dialogue.scan')}
        </button>
        <button
          onClick={() => requeue.mutate([...picked])}
          disabled={picked.size === 0 || requeue.isPending || requeue.isSuccess}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
        >
          <RotateCcw size={13} />
          {t('repair.duplicate_dialogue.requeue', { count: picked.size })}
        </button>
      </div>

      {requeue.isSuccess && (
        <p className="text-[11px] text-success">{t('repair.duplicate_dialogue.requeued')}</p>
      )}
      {requeue.isError && (
        <p className="text-[11px] text-error">{t('repair.duplicate_dialogue.requeue_failed')}</p>
      )}

      {scan && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          {scan.count === 0 ? (
            <p className="text-muted">{t('repair.duplicate_dialogue.none')}</p>
          ) : (
            <>
              <p className="text-muted">
                {t('repair.duplicate_dialogue.found', { count: scan.count })}
              </p>
              <ul className="space-y-3 max-h-80 overflow-y-auto">
                {scan.groups.slice(0, SHOWN).map(group => (
                  <li key={`${group.series}|${group.members[0].sidecar}`} className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-foreground font-medium">{group.series}</span>
                      <span className="text-muted">
                        {group.language} · {group.format} · {group.dialogue_lines}
                      </span>
                      {group.undecided && (
                        <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-warning-bg text-warning">
                          {t('repair.duplicate_dialogue.undecided')}
                        </span>
                      )}
                    </div>
                    <ul className="space-y-0.5">
                      {group.members.map(m => {
                        const name = m.sidecar.split('/').pop() ?? m.sidecar;
                        return (
                          <li key={m.sidecar} className="flex items-start gap-2 break-all">
                            <input
                              type="checkbox"
                              aria-label={name}
                              checked={picked.has(m.sidecar)}
                              onChange={() => toggle(m.sidecar)}
                              className="mt-0.5"
                            />
                            <span>
                              <span className="text-foreground">{name}</span>
                              <span className="text-muted">
                                {' '}
                                — {t(`repair.duplicate_dialogue.provenance_${m.provenance}`)}
                                {m.release ? `: ${m.release}` : ''}
                              </span>
                            </span>
                          </li>
                        );
                      })}
                    </ul>
                  </li>
                ))}
              </ul>
              {scan.count > SHOWN && (
                <p className="text-[11px] text-muted">
                  {t('repair.duplicate_dialogue.more', { count: scan.count - SHOWN })}
                </p>
              )}
            </>
          )}
          {scan.capped && (
            <p className="text-[11px] text-warning">{t('repair.duplicate_dialogue.capped')}</p>
          )}
        </div>
      )}
    </div>
  );
}
