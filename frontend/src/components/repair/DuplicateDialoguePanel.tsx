/**
 * Episodes of one series whose subtitles hold the very same dialogue.
 *
 * Two episodes never share their dialogue, so one file of each group belongs to
 * another episode. The audit reads every sidecar of the library, which takes
 * minutes, so it runs in the background: the panel shows the last finished
 * result at once and the progress of a running pass. When the release names
 * settle which file is wrong, it is pre-selected — on the shown page only;
 * otherwise the group is marked undecided and the user ticks the file to send
 * back. Nothing moves before the count was confirmed; the files go to the
 * subtitle trash (restorable) and the episode is searched again.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Loader2, RotateCcw } from 'lucide-react'
import {
  cancelDuplicateDialogue,
  getDuplicateDialogue,
  requeueDuplicateDialogue,
  runDuplicateDialogue,
} from '@/api/system/repair'
import { ConfirmModal } from '@/components/shared/ConfirmModal'
import { DuplicateDialogueGroup } from './DuplicateDialogueGroup'

const PAGE_SIZE = 25
const POLL_MS = 2000
const QUERY_KEY = ['repair-duplicate-dialogue']

export function DuplicateDialoguePanel({ language }: { language: string }) {
  const { t } = useTranslation('common')
  const qc = useQueryClient()
  const [page, setPage] = useState(0)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [confirming, setConfirming] = useState(false)

  const scan = useQuery({
    queryKey: QUERY_KEY,
    queryFn: getDuplicateDialogue,
    refetchInterval: (q) => (q.state.data?.job.running ? POLL_MS : false),
  })
  const data = scan.data
  const running = data?.job.running ?? false

  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY })
  const run = useMutation({
    mutationFn: () => runDuplicateDialogue(language || undefined),
    onSettled: refresh,
  })
  const stop = useMutation({ mutationFn: cancelDuplicateDialogue, onSettled: refresh })
  const requeue = useMutation({
    mutationFn: (paths: string[]) => requeueDuplicateDialogue(paths),
    onSettled: () => setConfirming(false),
    onSuccess: (res) => {
      // The list still names the files that just moved: read the library again
      // (fast, the fingerprints are cached).
      if (res.requeued > 0) run.mutate()
    },
  })

  const pages = Math.max(1, Math.ceil((data?.groups.length ?? 0) / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const shown = useMemo(
    () => (data?.groups ?? []).slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE),
    [data?.groups, current],
  )

  // Only what is on the page can be selected: the suggestions of its decided
  // groups start ticked, an undecided group is the user's pick.
  useEffect(() => {
    setPicked(
      new Set(
        shown
          .filter((g) => !g.undecided)
          .flatMap((g) => g.members.filter((m) => m.flagged).map((m) => m.sidecar)),
      ),
    )
  }, [shown])

  const toggle = (path: string) =>
    setPicked((prev) => {
      const next = new Set(prev)
      if (next.has(path)) next.delete(path)
      else next.add(path)
      return next
    })

  const goTo = (next: number) => {
    requeue.reset()
    setPage(next)
  }

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <Copy size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">
            {t('repair.duplicate_dialogue.title')}
          </h3>
          <p className="text-xs text-muted mt-1">{t('repair.duplicate_dialogue.intro')}</p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={() => {
            requeue.reset()
            run.mutate()
          }}
          disabled={running || run.isPending}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {running ? t('repair.scanning') : t('repair.duplicate_dialogue.scan')}
        </button>
        {running && (
          <button
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.duplicate_dialogue.stop')}
          </button>
        )}
        <button
          onClick={() => setConfirming(true)}
          disabled={picked.size === 0 || running || requeue.isPending}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
        >
          <RotateCcw size={13} />
          {t('repair.duplicate_dialogue.requeue', { count: picked.size })}
        </button>
      </div>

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
              <p className="text-muted">{t('repair.duplicate_dialogue.found', { count: data.count })}</p>
              <ul className="space-y-2 max-h-96 overflow-y-auto">
                {shown.map((group) => (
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
                  <span>
                    {t('repair.duplicate_dialogue.page', { page: current + 1, pages })}
                  </span>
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
        message={t('repair.duplicate_dialogue.confirm_message', { count: picked.size })}
        confirmLabel={t('repair.duplicate_dialogue.confirm_button')}
        onConfirm={() => requeue.mutate([...picked])}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
