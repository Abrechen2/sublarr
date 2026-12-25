/**
 * Episodes of one series whose subtitles hold the very same dialogue.
 *
 * Two episodes never share their dialogue, so one file of each group belongs to
 * another episode. The audit reads every sidecar of the library, which takes
 * minutes, so it runs in the background: the panel shows the last finished
 * result at once and the progress of a running pass; opening it never scans.
 * The groups fall into three disjoint kinds: locked (a repeated section or a
 * doubled video: nothing may move), manual (the witnesses cannot name the wrong
 * file: the user picks) and suggested. Nothing is ticked on its own: the
 * suggestions are taken with an explicit button, the selection survives paging
 * and a new scan discards what is no longer listed. Confirmed files go to the
 * subtitle trash (restorable) and the episode is searched again.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Copy, Loader2, RotateCcw } from 'lucide-react';
import {
  cancelDuplicateDialogue,
  getDuplicateDialogue,
  requeueDuplicateDialogue,
  runDuplicateDialogue,
} from '@/api/system/repair';
import { ConfirmModal } from '@/components/shared/ConfirmModal';
import { DuplicateDialogueGroup, groupKind, type GroupKind } from './DuplicateDialogueGroup';

const PAGE_SIZE = 25;
const POLL_MS = 2000;
const QUERY_KEY = ['repair-duplicate-dialogue'];
const KINDS: readonly GroupKind[] = ['suggested', 'manual', 'locked'];

export function DuplicateDialoguePanel({ language }: { language: string }) {
  const { t } = useTranslation('common');
  const qc = useQueryClient();
  const [chosen, setChosen] = useState<GroupKind | null>(null);
  const [page, setPage] = useState(0);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [confirming, setConfirming] = useState(false);

  const scan = useQuery({
    queryKey: QUERY_KEY,
    staleTime: POLL_MS,
    queryFn: getDuplicateDialogue,
    refetchInterval: q => (q.state.data?.job.running ? POLL_MS : false),
  });
  const data = scan.data;
  const running = data?.job.running ?? false;

  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY });
  const run = useMutation({
    mutationFn: () => runDuplicateDialogue(language || undefined),
    onSettled: refresh,
  });
  const stop = useMutation({ mutationFn: cancelDuplicateDialogue, onSettled: refresh });
  // One request at a time: a double click or a repeated Enter must not send twice.
  const sending = useRef(false);
  const requeue = useMutation({
    mutationFn: (paths: string[]) => requeueDuplicateDialogue(paths),
    onSettled: () => {
      sending.current = false;
      setConfirming(false);
    },
    onSuccess: res => {
      setPicked(new Set());
      // The list still names the files that just moved: read the library again
      // (fast, the fingerprints are cached).
      if (res.requeued > 0) run.mutate();
    },
  });

  const byKind = useMemo(() => {
    const out: Record<GroupKind, NonNullable<typeof data>['groups']> = {
      suggested: [],
      manual: [],
      locked: [],
    };
    for (const group of data?.groups ?? []) out[groupKind(group)].push(group);
    return out;
  }, [data]);

  // A new scan replaces the list: what is no longer in an unlocked group is dropped
  // from the selection, so nothing stale reaches the confirmation.
  const selectable = useMemo(
    () =>
      new Set([...byKind.suggested, ...byKind.manual].flatMap(g => g.members.map(m => m.sidecar))),
    [byKind]
  );
  useEffect(() => {
    setPicked(prev => {
      const next = new Set([...prev].filter(p => selectable.has(p)));
      return next.size === prev.size ? prev : next;
    });
  }, [selectable]);

  // Until the user picks a tab, the first one that has groups opens.
  const kind = chosen ?? KINDS.find(k => byKind[k].length > 0) ?? 'suggested';
  // A new scan result (also one started elsewhere) replaces what the selection was made
  // on: the selection and an open confirmation go. Paging, tabs and fetching the same
  // result again keep both. While a scan runs nothing stale can be confirmed.
  const resultKey = data ? `${data.finished_at ?? ''}|${data.params?.language ?? ''}` : null;
  const seenKey = useRef<string | null>(null);
  useEffect(() => {
    if (resultKey === null) return;
    if (seenKey.current !== null && seenKey.current !== resultKey) {
      setPicked(new Set());
      setConfirming(false);
    }
    seenKey.current = resultKey;
  }, [resultKey]);
  useEffect(() => {
    if (running) setConfirming(false);
  }, [running]);

  // Language: the field steers the next scan; the result may stem from another one.
  const wanted = language.trim().toLowerCase();
  const languageOf = useMemo(() => {
    const map = new Map<string, string>();
    for (const g of [...byKind.suggested, ...byKind.manual])
      for (const m of g.members) map.set(m.sidecar, g.language);
    return map;
  }, [byKind]);
  const inWanted = (path: string) =>
    !wanted || (languageOf.get(path) ?? '').toLowerCase() === wanted;
  useEffect(() => {
    setPicked(prev => {
      const next = new Set([...prev].filter(inWanted));
      return next.size === prev.size ? prev : next;
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, languageOf]);
  const scanLanguage = data?.params?.language ?? null;
  const scopeDiffers =
    wanted !== '' && (scanLanguage === null || scanLanguage.toLowerCase() !== wanted);

  const groups = byKind[kind];
  const pages = Math.max(1, Math.ceil(groups.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const shown = groups.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);

  const suggestionsOf = (list: typeof groups) =>
    list.flatMap(g => g.members.filter(m => m.flagged).map(m => m.sidecar));
  const pageSuggestions = suggestionsOf(shown).filter(inWanted);
  const allSuggestions = suggestionsOf(byKind.suggested).filter(inWanted);

  const take = (paths: string[]) => setPicked(prev => new Set([...prev, ...paths]));
  const toggle = (path: string) =>
    setPicked(prev => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else next.add(path);
      return next;
    });
  const goTo = (next: number) => {
    requeue.reset();
    setPage(next);
  };
  const chooseKind = (next: GroupKind) => {
    setChosen(next);
    setPage(0);
  };

  const pickedByLanguage = useMemo(() => {
    const counts = new Map<string, number>();
    for (const path of picked) {
      const lang = languageOf.get(path) ?? '?';
      counts.set(lang, (counts.get(lang) ?? 0) + 1);
    }
    return [...counts.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [picked, languageOf]);

  const submit = () => {
    if (sending.current) return;
    sending.current = true;
    requeue.mutate([...picked]);
  };

  const groupsOfPicked = useMemo(() => {
    const owners = new Set<string>();
    for (const g of [...byKind.suggested, ...byKind.manual])
      if (g.members.some(m => picked.has(m.sidecar)))
        owners.add(`${g.series}|${g.members[0].sidecar}`);
    return owners.size;
  }, [byKind, picked]);

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-2">
        <Copy size={16} className="mt-0.5 shrink-0 text-warning" />
        <details data-testid="dup-intro" className="text-xs text-muted">
          <summary className="cursor-pointer select-none">
            {t('repair.duplicate_dialogue.intro_summary')}
          </summary>
          <details className="text-xs text-muted mt-1"><summary className="cursor-pointer">{t('studio.roleDetails')}</summary><p className="m-0 mt-1">{t('repair.duplicate_dialogue.intro')}</p></details>
        </details>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={() => {
            requeue.reset();
            run.mutate();
          }}
          disabled={running || run.isPending}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {running ? t('repair.scanning') : t('repair.duplicate_dialogue.scan')}
        </button>
        {running && (
          <button
            disabled={stop.isPending}
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.duplicate_dialogue.stop')}
          </button>
        )}
      </div>

      {running && stop.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.stop_failed')}</p>
      )}
      {running && data && (
        <p className="flex items-center gap-2 text-[11px] text-muted">
          <Loader2 size={13} className="animate-spin" />
          {t('repair.duplicate_dialogue.progress', {
            done: data.job.done,
            total: data.job.total,
            files: data.job.files_read,
          })}
        </p>
      )}
      {scan.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.duplicate_dialogue.load_failed')}
        </p>
      )}
      {run.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.duplicate_dialogue.start_failed')}
        </p>
      )}
      {!running && data?.job.error && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.duplicate_dialogue.scan_failed', { error: data.job.error })}
        </p>
      )}
      {requeue.isSuccess &&
        (requeue.data.requeued > 0 ? (
          <p className="text-[11px] text-success">
            {t('repair.duplicate_dialogue.requeued', { count: requeue.data.requeued })}
          </p>
        ) : (
          <p className="text-[11px] text-warning">{t('repair.duplicate_dialogue.requeued_none')}</p>
        ))}
      {requeue.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.duplicate_dialogue.requeue_failed')}
        </p>
      )}

      {data && !data.scanned && !running && (
        <p className="text-xs text-muted">{t('repair.duplicate_dialogue.never_scanned')}</p>
      )}

      {data?.scanned && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          {data.finished_at && (
            <p className="text-[11px] text-muted">
              {t('repair.duplicate_dialogue.last_scan', {
                when: new Date(data.finished_at).toLocaleString(),
              })}
            </p>
          )}
          {data.count === 0 ? (
            <p className="text-muted">{t('repair.duplicate_dialogue.none')}</p>
          ) : (
            <>
              <p className="text-muted">
                {t('repair.duplicate_dialogue.found', { count: data.count })}
              </p>
              <p className="text-[11px] text-muted" data-testid="dup-scope">
                {scanLanguage
                  ? t('repair.duplicate_dialogue.scope_language', { language: scanLanguage })
                  : t('repair.duplicate_dialogue.scope_all')}
              </p>
              {scopeDiffers && (
                <p className="text-[11px] text-warning" data-testid="dup-scope-mismatch">
                  {t('repair.duplicate_dialogue.scope_mismatch', { language: wanted })}
                </p>
              )}
              <div role="tablist" className="flex flex-wrap gap-2">
                {KINDS.map(k => (
                  <button
                    key={k}
                    role="tab"
                    aria-selected={kind === k}
                    data-testid={`dup-tab-${k}`}
                    onClick={() => chooseKind(k)}
                    className={`rounded px-2.5 py-1 text-[11px] font-medium border ${
                      kind === k
                        ? 'border-accent text-accent bg-accent-bg'
                        : 'border-border text-muted'
                    }`}
                  >
                    {t(`repair.duplicate_dialogue.kind_${k}`, { count: byKind[k].length })}
                  </button>
                ))}
              </div>
              <p className="text-[11px] text-muted" data-testid="dup-kind-hint">
                {t(`repair.duplicate_dialogue.kind_${kind}_hint`)}
              </p>
              {kind !== 'locked' && (
                <div className="flex flex-wrap items-center gap-2 text-[11px]">
                  {kind === 'suggested' && (
                    <>
                      <button
                        data-testid="dup-take-page"
                        onClick={() => take(pageSuggestions)}
                        disabled={pageSuggestions.length === 0}
                        className="rounded px-2 py-1 border border-border disabled:opacity-50"
                      >
                        {t('repair.duplicate_dialogue.take_page', {
                          count: pageSuggestions.length,
                        })}
                      </button>
                      <button
                        data-testid="dup-take-all"
                        onClick={() => take(allSuggestions)}
                        disabled={allSuggestions.length === 0}
                        className="rounded px-2 py-1 border border-border disabled:opacity-50"
                      >
                        {t('repair.duplicate_dialogue.take_all', { count: allSuggestions.length })}
                      </button>
                    </>
                  )}
                  <button
                    onClick={() => setPicked(new Set())}
                    disabled={picked.size === 0}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.duplicate_dialogue.clear')}
                  </button>
                  <span data-testid="dup-selected" className="text-muted">
                    {t('repair.duplicate_dialogue.selected', {
                      files: picked.size,
                      groups: groupsOfPicked,
                    })}
                  </span>
                  <button
                    onClick={() => setConfirming(true)}
                    disabled={picked.size === 0 || running || requeue.isPending}
                    className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
                  >
                    <RotateCcw size={13} />
                    {t('repair.duplicate_dialogue.requeue', { count: picked.size })}
                  </button>
                </div>
              )}
              <ul className="space-y-2 max-h-96 overflow-y-auto">
                {shown.map(group => (
                  <DuplicateDialogueGroup
                    key={`${group.series}|${group.members[0].sidecar}`}
                    group={group}
                    picked={picked}
                    onToggle={toggle}
                  />
                ))}
              </ul>
              {pages > 1 && (
                <div className="flex items-center gap-2 text-[11px] text-muted">
                  <button
                    onClick={() => goTo(current - 1)}
                    disabled={current === 0}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.duplicate_dialogue.prev')}
                  </button>
                  <span>{t('repair.duplicate_dialogue.page', { page: current + 1, pages })}</span>
                  <button
                    onClick={() => goTo(current + 1)}
                    disabled={current >= pages - 1}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.duplicate_dialogue.next')}
                  </button>
                </div>
              )}
            </>
          )}
          {data.cancelled && (
            <p className="text-[11px] text-warning">{t('repair.duplicate_dialogue.cancelled')}</p>
          )}
        </div>
      )}

      <ConfirmModal
        open={confirming}
        title={t('repair.duplicate_dialogue.confirm_title')}
        message={
          <div className="space-y-2">
            <p className="m-0">
              {t('repair.duplicate_dialogue.confirm_message', { count: picked.size })}
            </p>
            <ul
              data-testid="dup-confirm-list"
              className="m-0 max-h-48 list-none space-y-0.5 overflow-y-auto p-0 text-[11px] break-all"
            >
              {[...picked].sort().map(path => (
                <li key={path}>{path.split('/').pop()}</li>
              ))}
            </ul>
            <p data-testid="dup-confirm-languages" className="m-0 text-[11px]">
              {pickedByLanguage.map(([lang, n]) => `${lang}: ${n}`).join(' · ')}
            </p>
          </div>
        }
        confirmLabel={t('repair.duplicate_dialogue.confirm_button')}
        busy={requeue.isPending}
        onConfirm={submit}
        onCancel={() => setConfirming(false)}
      />
    </div>
  );
}
