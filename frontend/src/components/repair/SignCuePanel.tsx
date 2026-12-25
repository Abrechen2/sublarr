/**
 * Sign cues inside full SRT sidecars (a place name or "Item-Box" that stays on screen over the
 * dialogue). The scan runs in the background and lists, per file, the cues that are signs:
 * `strong` ones (two signals) and `possible` ones, each with the speech it hides. Cleaning
 * removes only the ticked cues; the original is kept as a backup. Nothing is ticked by itself.
 */
import { StudioLink } from '@/components/shared/StudioLink'
import { useEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eraser, Loader2, ScanText } from 'lucide-react'
import {
  cancelSignCues,
  cleanSignCues,
  getSignCues,
  runSignCues,
  type SignCueFinding,
} from '@/api/system/repair'
import { ConfirmModal } from '@/components/shared/ConfirmModal'

const PAGE_SIZE = 20
const POLL_MS = 2000
const QUERY_KEY = ['repair-sign-cues']

const fileName = (path: string) => path.split('/').pop() ?? path
const clock = (ms: number) => {
  const s = Math.floor(ms / 1000)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function SignCuePanel({ language }: { language: string }) {
  const { t } = useTranslation('common')
  const qc = useQueryClient()
  const [page, setPage] = useState(0)
  const [picked, setPicked] = useState<Record<string, Set<number>>>({})
  const [handled, setHandled] = useState<Set<string>>(new Set())
  const [confirming, setConfirming] = useState(false)

  const scan = useQuery({
    queryKey: QUERY_KEY,
    staleTime: POLL_MS,
    queryFn: getSignCues,
    refetchInterval: (q) => (q.state.data?.job.running ? POLL_MS : false),
  })
  const data = scan.data
  const running = data?.job.running ?? false
  const refresh = () => qc.invalidateQueries({ queryKey: QUERY_KEY })

  const run = useMutation({ mutationFn: () => runSignCues(language || undefined), onSettled: refresh })
  const stop = useMutation({ mutationFn: cancelSignCues, onSettled: refresh })

  // Positions must never be submitted with a fresh hash from a different scan.
  // React Query structurally shares identical results across status polls.
  useEffect(() => {
    setPicked({})
    setConfirming(false)
    setPage(0)
  }, [data?.findings, data?.finished_at, running, language])
  useEffect(() => setHandled(new Set()), [data?.findings, data?.finished_at])

  const findings = useMemo(
    () => (data?.findings ?? []).filter((f) => !handled.has(f.sidecar)),
    [data?.findings, handled],
  )
  const pages = Math.max(1, Math.ceil(findings.length / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const shown = findings.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE)

  const total = Object.values(picked).reduce((n, s) => n + s.size, 0)
  const files = Object.values(picked).filter((s) => s.size > 0).length

  const clean = useMutation({
    mutationFn: () => {
      const items = findings
        .filter((f) => (picked[f.sidecar]?.size ?? 0) > 0)
        .map((f) => ({
          path: f.sidecar,
          positions: [...picked[f.sidecar]],
          sha256: f.sha256,
        }))
      return cleanSignCues(items).then((result) => ({ result, items }))
    },
    onSettled: () => setConfirming(false),
    onSuccess: ({ result, items }) => {
      // The server returns aggregate counts, not the paths of skipped files.
      if (result.cleaned === items.length) {
        setHandled((prev) => new Set([...prev, ...items.map((i) => i.path)]))
      }
      setPicked({})
    },
  })

  const partial = clean.isSuccess && (clean.data.result.cleaned ?? 0) < clean.data.items.length
  const blocked = running || run.isPending || scan.isError || clean.isPending

  const toggleFile = (f: SignCueFinding) =>
    setPicked((prev) => {
      const next = { ...prev }
      if ((next[f.sidecar]?.size ?? 0) > 0) delete next[f.sidecar]
      else next[f.sidecar] = new Set(f.signs.filter((s) => s.confidence === 'strong').map((s) => s.position))
      return next
    })

  const toggleSign = (f: SignCueFinding, position: number) =>
    setPicked((prev) => {
      const set = new Set(prev[f.sidecar] ?? [])
      if (set.has(position)) set.delete(position)
      else set.add(position)
      return { ...prev, [f.sidecar]: set }
    })

  const pickAllStrong = () =>
    setPicked(
      Object.fromEntries(
        shown
          .filter((f) => f.strong > 0)
          .map((f) => [f.sidecar, new Set(f.signs.filter((s) => s.confidence === 'strong').map((s) => s.position))]),
      ),
    )

  return (
    <div className="space-y-3 border-t border-border pt-4" data-testid="sign-cue-panel">
      <div className="flex items-start gap-2">
        <ScanText size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">{t('repair.sign_cues.title')}</h3>
          <details className="text-xs text-muted mt-1"><summary className="cursor-pointer">{t('studio.roleDetails')}</summary><p className="text-xs text-muted mt-1">{t('repair.sign_cues.intro')}</p></details>
        </div>
      </div>


      <div className="flex flex-wrap items-center gap-2">
        <button
          onClick={() => {
            clean.reset()
            setHandled(new Set())
            setPicked({})
            run.mutate()
          }}
          disabled={running || run.isPending || clean.isPending}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {running ? t('repair.scanning') : t('repair.sign_cues.scan')}
        </button>
        {running && (
          <button
            disabled={stop.isPending}
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.sign_cues.stop')}
          </button>
        )}
        <button
          onClick={pickAllStrong}
          disabled={blocked || shown.every((f) => f.strong === 0)}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {t('repair.sign_cues.pick_strong')}
        </button>
        <button
          onClick={() => setConfirming(true)}
          disabled={total === 0 || blocked}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
        >
          <Eraser size={13} />
          {t('repair.sign_cues.clean', { count: total })}
        </button>
      </div>

      {running && stop.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.stop_failed')}</p>
      )}
      {running && data && (
        <p className="flex items-center gap-2 text-[11px] text-muted">
          <Loader2 size={13} className="animate-spin" />
          {t('repair.sign_cues.progress', { done: data.job.done, total: data.job.total })}
        </p>
      )}
      {(scan.isError || run.isError) && (
        <p role="alert" className="text-[11px] text-error">{t('repair.sign_cues.failed')}</p>
      )}
      {!running && data?.job.error && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.sign_cues.scan_failed', { error: data.job.error })}
        </p>
      )}
      {clean.isSuccess && (
        <p role="status" className={partial ? 'text-[11px] text-warning' : 'text-[11px] text-success'} data-testid="sign-cue-result">
          {t('repair.sign_cues.cleaned', {
            count: clean.data.result.cleaned ?? 0,
            skipped: Object.entries(clean.data.result)
              .filter(([k]) => k !== 'cleaned')
              .reduce((n, [, v]) => n + v, 0),
          })}
          {partial && <span className="block">{t('repair.sign_cues.partial')}</span>}
        </p>
      )}
      {clean.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.sign_cues.clean_failed')}</p>
      )}

      {data && !data.scanned && !running && (
        <p className="text-xs text-muted">{t('repair.sign_cues.never_scanned')}</p>
      )}

      {data?.scanned && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          {data.finished_at && (
            <p className="text-[11px] text-muted">
              {t('repair.sign_cues.last_scan', { when: new Date(data.finished_at).toLocaleString() })}
            </p>
          )}
          {data.auto_cleaned && (
            <p className="text-[11px] text-success" data-testid="sign-cue-auto-result">
              {t('repair.sign_cues.auto_result', {
                files: data.auto_cleaned.cleaned ?? 0,
                cues: data.auto_cleaned.cues ?? 0,
                skipped: Object.entries(data.auto_cleaned)
                  .filter(([k]) => k !== 'cleaned' && k !== 'cues')
                  .reduce((n, [, v]) => n + v, 0),
              })}
            </p>
          )}
          {findings.length === 0 ? (
            <p className="text-muted">{t('repair.sign_cues.none')}</p>
          ) : (
            <>
              <p className="text-muted">
                {t('repair.sign_cues.found', { files: findings.length, strong: data.strong, possible: data.possible })}
              </p>
              <ul className="space-y-2 max-h-96 overflow-y-auto">
                {shown.map((f) => (
                  <li key={f.sidecar} className="rounded-md border border-border p-2 space-y-1.5">
                    <label className="flex items-start gap-2 break-all">
                      <input
                        type="checkbox"
                        aria-label={fileName(f.sidecar)}
                        disabled={blocked}
                        checked={(picked[f.sidecar]?.size ?? 0) > 0}
                        onChange={() => toggleFile(f)}
                        className="mt-0.5"
                      />
                      <span className="shrink-0 rounded bg-surface-hover px-1.5 py-0.5 font-mono text-[10px] text-foreground">
                        {f.language}
                      </span>
                      <span className="text-foreground">{fileName(f.sidecar)}</span>
                    </label>
                    <ul className="pl-6 space-y-0.5">
                      {f.signs.map((s) => (
                        <li key={s.position} className="flex items-center gap-2">
                          <input
                            type="checkbox"
                            aria-label={`${s.text} ${clock(s.start_ms)}`}
                            disabled={blocked}
                            checked={picked[f.sidecar]?.has(s.position) ?? false}
                            onChange={() => toggleSign(f, s.position)}
                          />
                          <span className="font-mono text-[10px] text-muted">{clock(s.start_ms)}</span>
                          <span className="text-foreground">{s.text}</span>
                          <StudioLink path={f.sidecar} video={f.video} at={s.start_ms} text={s.text} />
                          <span
                            className={`rounded px-1 text-[10px] ${
                              s.confidence === 'strong' ? 'bg-success-bg text-success' : 'bg-warning-bg text-warning'
                            }`}
                          >
                            {t(`repair.sign_cues.${s.confidence}`)}
                          </span>
                          {s.confirmed && (
                            <span className="rounded bg-success-bg px-1 text-[10px] text-success">
                              {t('repair.sign_cues.confirmed')}
                            </span>
                          )}
                          {s.under && (
                            <span className="truncate text-[10px] text-muted" title={s.under}>
                              {t('repair.sign_cues.under', { text: s.under })}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
              {pages > 1 && (
                <div className="flex items-center gap-2 text-[11px] text-muted">
                  <button
                    onClick={() => setPage(current - 1)}
                    disabled={current === 0}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.language_agreement.prev')}
                  </button>
                  <span>{t('repair.language_agreement.page', { page: current + 1, pages })}</span>
                  <button
                    onClick={() => setPage(current + 1)}
                    disabled={current >= pages - 1}
                    className="rounded px-2 py-1 border border-border disabled:opacity-50"
                  >
                    {t('repair.language_agreement.next')}
                  </button>
                </div>
              )}
            </>
          )}
          {data.truncated && (
            <p className="text-[11px] text-warning">{t('repair.sign_cues.truncated')}</p>
          )}
          {data.cancelled && <p className="text-[11px] text-warning">{t('repair.sign_cues.cancelled')}</p>}
        </div>
      )}

      <ConfirmModal
        open={confirming && total > 0 && !running && !scan.isError}
        busy={clean.isPending}
        title={t('repair.sign_cues.confirm_title')}
        message={t('repair.sign_cues.confirm_message', { count: total, files })}
        confirmLabel={t('repair.sign_cues.confirm_button')}
        onConfirm={() => clean.mutate()}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
