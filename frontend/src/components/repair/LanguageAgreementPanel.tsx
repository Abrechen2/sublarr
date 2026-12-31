/**
 * Sidecars that do not belong to their video, named by the video's own evidence.
 *
 * Two subtitle files that disagree do not say which one is wrong, so the audit
 * lists a file only when a witness names it: an embedded track, the video's
 * length, or the same dialogue next to another episode. Disagreements nobody
 * could attribute are a number, never a list. The audit runs in the background;
 * the panel shows the last finished result and the progress of a running pass.
 * Nothing is selected by itself and nothing moves before the count was
 * confirmed; the picked files go to the subtitle trash (restorable) and their
 * language is searched again.
 */
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileWarning, Loader2, RotateCcw } from 'lucide-react'
import {
  cancelLanguageAgreement,
  getLanguageAgreement,
  requeueLanguageAgreement,
  type AgreementRequeueItem,
  runLanguageAgreement,
} from '@/api/system/repair'
import { ConfirmModal } from '@/components/shared/ConfirmModal'
import { LanguageAgreementFinding } from './LanguageAgreementFinding'

const PAGE_SIZE = 25
const POLL_MS = 2000
const QUERY_KEY = ['repair-language-agreement']

export function LanguageAgreementPanel({ language }: { language: string }) {
  const { t } = useTranslation('common')
  const qc = useQueryClient()
  const [page, setPage] = useState(0)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [confirming, setConfirming] = useState(false)

  const scan = useQuery({
    queryKey: QUERY_KEY,
    staleTime: POLL_MS,
    queryFn: getLanguageAgreement,
    refetchInterval: (q) => (q.state.data?.job.running ? POLL_MS : false),
  })
  const data = scan.data
  const running = data?.job.running ?? false

  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY })
  const run = useMutation({
    mutationFn: () => runLanguageAgreement(language || undefined),
    onSettled: refresh,
  })
  const stop = useMutation({ mutationFn: cancelLanguageAgreement, onSettled: refresh })
  const requeue = useMutation({
    mutationFn: (items: AgreementRequeueItem[]) => requeueLanguageAgreement(items),
    onSettled: () => setConfirming(false),
    onSuccess: (res) => {
      // The list still names the files that just moved: read the library again
      // (the embedded tracks are cached).
      if (res.requeued > 0) run.mutate()
    },
  })

  const pages = Math.max(1, Math.ceil((data?.findings.length ?? 0) / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const shown = useMemo(
    () => (data?.findings ?? []).slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE),
    [data?.findings, current],
  )

  // Only what is on the page can be selected, and nothing starts ticked: the
  // audit suggests, the user decides.
  useEffect(() => {
    setPicked(new Set())
    setConfirming(false)
  }, [shown, language, running, data?.finished_at])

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

  const chosen = () =>
    shown
      .filter((f) => picked.has(f.culprit))
      .map((f) => ({
        video: f.video,
        language: f.language_a,
        path: f.culprit,
        mtime_ns: f.culprit_mtime_ns,
        size: f.culprit_size,
        sha256: f.culprit_sha256 ?? undefined,
      }))

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <FileWarning size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">
            {t('repair.language_agreement.title')}
          </h3>
          <details className="text-xs text-muted mt-1"><summary className="cursor-pointer">{t('studio.roleDetails')}</summary><p className="text-xs text-muted mt-1">{t('repair.language_agreement.intro')}</p></details>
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
          {running ? t('repair.scanning') : t('repair.language_agreement.scan')}
        </button>
        {running && (
          <button
            disabled={stop.isPending}
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.language_agreement.stop')}
          </button>
        )}
        <button
          onClick={() => setConfirming(true)}
          disabled={picked.size === 0 || running || run.isPending || scan.isError || requeue.isPending}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
        >
          <RotateCcw size={13} />
          {t('repair.language_agreement.requeue', { count: picked.size })}
        </button>
      </div>

      {running && stop.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.stop_failed')}</p>
      )}
      {running && data && (
        <p className="flex items-center gap-2 text-[11px] text-muted">
          <Loader2 size={13} className="animate-spin" />
          {t('repair.language_agreement.progress', { done: data.job.done, total: data.job.total })}
        </p>
      )}
      {scan.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.language_agreement.load_failed')}
        </p>
      )}
      {run.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.language_agreement.start_failed')}
        </p>
      )}
      {!running && data?.job.error && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.language_agreement.scan_failed', { error: data.job.error })}
        </p>
      )}
      {requeue.isSuccess &&
        (requeue.data.requeued > 0 ? (
          <p className="text-[11px] text-success">
            {t('repair.language_agreement.requeued', { count: requeue.data.requeued })}
          </p>
        ) : (
          <p className="text-[11px] text-warning">{t('repair.language_agreement.requeued_none')}</p>
        ))}
      {requeue.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.language_agreement.requeue_failed')}
        </p>
      )}

      {data && !data.scanned && !running && (
        <p className="text-xs text-muted">{t('repair.language_agreement.never_scanned')}</p>
      )}

      {data?.scanned && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          {data.finished_at && (
            <p className="text-[11px] text-muted">
              {t('repair.language_agreement.last_scan', {
                when: new Date(data.finished_at).toLocaleString(),
              })}
            </p>
          )}
          {data.count === 0 ? (
            <p className="text-muted">{t('repair.language_agreement.none')}</p>
          ) : (
            <>
              <p className="text-muted">{t('repair.language_agreement.found', { count: data.count })}</p>
              <ul className="space-y-2 max-h-96 overflow-y-auto">
                {shown.map((finding) => (
                  <LanguageAgreementFinding
                    key={finding.culprit}
                    finding={finding}
                    checked={picked.has(finding.culprit)}
                    onToggle={() => toggle(finding.culprit)}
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
                    {t('repair.language_agreement.prev')}
                  </button>
                  <span>{t('repair.language_agreement.page', { page: current + 1, pages })}</span>
                  <button
                    onClick={() => goTo(current + 1)}
                    disabled={current >= pages - 1}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.language_agreement.next')}
                  </button>
                </div>
              )}
            </>
          )}
          {data.unclear > 0 && (
            <p className="text-[11px] text-muted">
              {t('repair.language_agreement.unclear', { count: data.unclear })}
            </p>
          )}
          {data.pending > 0 && (
            <p className="text-[11px] text-warning">
              {t('repair.language_agreement.pending', { count: data.pending })}
            </p>
          )}
          {data.cancelled && (
            <p className="text-[11px] text-warning">{t('repair.language_agreement.cancelled')}</p>
          )}
        </div>
      )}

      <ConfirmModal
        open={confirming && picked.size > 0 && !running && !scan.isError}
        busy={requeue.isPending}
        title={t('repair.language_agreement.confirm_title')}
        message={t('repair.language_agreement.confirm_message', { count: picked.size })}
        confirmLabel={t('repair.language_agreement.confirm_button')}
        onConfirm={() => requeue.mutate(chosen())}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
