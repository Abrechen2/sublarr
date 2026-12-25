/**
 * Clean up embedded tracks: every embedded text subtitle as a sidecar, tracks of
 * unwanted languages out of the container.
 *
 * Previewing is free (it probes one page of videos and writes nothing). A run
 * is a dry run first; the real run asks for confirmation with the numbers, and
 * each action needs its setting switched on under Stream management. One run
 * takes up to RUN_LIMIT videos; the next one resumes behind it, so "whole
 * library" really reaches the end, and the panel says how many are left.
 */
import { useState } from 'react'
import { useRepairPreview } from './useRepairPreview'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Eraser, Loader2 } from 'lucide-react'
import {
  cancelSweep,
  getSweepStatus,
  previewSweep,
  runSweep,
  type SweepPreview,
  type SweepScope,
} from '@/api/system/streamSweep'
import { ConfirmModal } from '@/components/shared/ConfirmModal'
import { DangerConfirmDialog } from '@/components/common/DangerConfirmDialog'
import { sweepExamples } from '@/components/common/dangerExamples'
import { StreamSweepTracks } from './StreamSweepTracks'

const RUN_LIMIT = 500

type ScopeKind = SweepScope['scope']

function errorCode(err: unknown): string {
  const data = (err as { response?: { data?: { code?: string } } })?.response?.data
  return data?.code ?? ''
}

export function StreamSweepPanel() {
  const { t } = useTranslation('common')
  const qc = useQueryClient()
  const [kind, setKind] = useState<ScopeKind>('all')
  const [seriesId, setSeriesId] = useState('')
  const [instance, setInstance] = useState('')
  const [path, setPath] = useState('')
  const [extract, setExtract] = useState(true)
  const [remove, setRemove] = useState(false)
  const [confirming, setConfirming] = useState(false)

  const scope: SweepScope = {
    scope: kind,
    ...(kind === 'series' ? { series_id: Number(seriesId), instance: instance || undefined } : {}),
    ...(kind === 'video' ? { path } : {}),
  }
  const seriesReady = seriesId !== '' && Number.isInteger(Number(seriesId))
  const scopeReady =
    kind === 'all' || (kind === 'series' && seriesReady) || (kind === 'video' && path !== '')

  const { data: status } = useQuery({
    queryKey: ['stream-sweep-status'],
    queryFn: getSweepStatus,
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })
  const load = useRepairPreview<SweepPreview>(
    (offset) => previewSweep(scope, offset),
    (prev, page) => ({
      ...page,
      videos: [...prev.videos, ...page.videos],
      counts: Object.fromEntries(
        Object.keys(page.counts).map((k) => [
          k,
          page.counts[k as keyof typeof page.counts] + prev.counts[k as keyof typeof prev.counts],
        ]),
      ) as SweepPreview['counts'],
    }),
  )
  const { preview } = load
  const running = status?.running ?? false
  const allowExtract = preview?.allow_extract ?? status?.allow_extract ?? false
  const allowRemove = preview?.allow_remove ?? status?.allow_remove ?? false
  const keepLanguages = preview?.keep_languages ?? status?.keep_languages ?? []

  const start = useMutation({
    mutationFn: (dry_run: boolean) =>
      // resume: a run that stopped at its limit goes on where it ended.
      runSweep(scope, { extract, remove: doRemove, dry_run, limit: RUN_LIMIT, resume: true }),
    onSuccess: (_, dryRun) => {
      if (!dryRun) load.clear()
      return qc.invalidateQueries({ queryKey: ['stream-sweep-status'] })
    },
    onSettled: () => setConfirming(false),
  })

  const stop = useMutation({ mutationFn: cancelSweep })

  const rows = (preview?.videos ?? []).flatMap((v) =>
    v.tracks.map((track) => ({ video: v.video, track })),
  )
  const counts = preview?.counts
  const extractCount = (counts?.extract ?? 0) + (counts?.extract_remove ?? 0)
  const removeCount = (counts?.remove ?? 0) + (counts?.extract_remove ?? 0)
  // Removal stays off while its setting is off, whatever the box was left at.
  const doRemove = remove && allowRemove
  const nothingChosen = !extract && !doRemove
  const blocked = extract && !allowExtract
  const canRun = scopeReady && !nothingChosen && !running && !start.isPending && !load.isPending
  const count = preview?.total_videos ?? 0
  const confirmMessage = t(
    count > 1 ? 'repair.stream_sweep.confirm_batch' : 'repair.stream_sweep.confirm_message',
    {
      extract: extract ? extractCount : 0,
      remove: doRemove ? removeCount : 0,
      videos: Math.min(count, RUN_LIMIT),
      ...(count > 1 && {
        shown: preview?.videos.length ?? 0,
        scope: t(`repair.stream_sweep.scope_${kind}`),
      }),
    },
  )
  const pct = status && status.total > 0 ? Math.round((status.done / status.total) * 100) : 0

  // A preview belongs to the scope it was made for: any change of it drops the plan.
  const dropPreview = () => {
    setConfirming(false)
    load.clear()
  }
  const changeScope = (next: ScopeKind) => {
    setKind(next)
    dropPreview()
  }
  const dryRunRows =
    status && status.dry_run && !running
      ? [...(status.recent ?? [])]
          .reverse()
          .flatMap((v) => (v.tracks ?? []).map((track) => ({ video: v.file, track })))
      : []

  let startError = ''
  if (start.isError) {
    const code = errorCode(start.error)
    startError = code === 'busy' ? t('repair.stream_sweep.busy')
      : code.endsWith('_disabled') ? t('repair.stream_sweep.refused')
      : t('repair.stream_sweep.failed')
  }

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <Eraser size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">{t('repair.stream_sweep.title')}</h3>
          <details className="text-xs text-muted mt-1"><summary className="cursor-pointer">{t('studio.roleDetails')}</summary><p className="text-xs text-muted mt-1">{t('repair.stream_sweep.intro')}</p></details>
          <p className="text-xs text-foreground mt-1" data-testid="sweep-keep-note">
            {keepLanguages.length > 0
              ? t('repair.stream_sweep.keep_note', { langs: keepLanguages.map((l) => l.toUpperCase()).join(', ') })
              : t('repair.stream_sweep.keep_note_empty')}
          </p>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <label className="text-xs text-muted">{t('repair.stream_sweep.scope')}</label>
        <select
          value={kind}
          onChange={(e) => changeScope(e.target.value as ScopeKind)}
          className="rounded border border-border bg-page px-2 py-1 text-xs"
        >
          <option value="all">{t('repair.stream_sweep.scope_all')}</option>
          <option value="series">{t('repair.stream_sweep.scope_series')}</option>
          <option value="video">{t('repair.stream_sweep.scope_video')}</option>
        </select>
        {kind === 'series' && (
          <>
            <input
              value={seriesId}
              onChange={(e) => {
                setSeriesId(e.target.value)
                dropPreview()
              }}
              placeholder={t('repair.stream_sweep.series_id')}
              className="w-28 rounded border border-border bg-page px-2 py-1 text-xs"
            />
            <input
              value={instance}
              onChange={(e) => {
                setInstance(e.target.value)
                dropPreview()
              }}
              placeholder={t('repair.stream_sweep.instance')}
              className="w-40 rounded border border-border bg-page px-2 py-1 text-xs"
            />
          </>
        )}
        {kind === 'video' && (
          <input
            value={path}
            onChange={(e) => {
              setPath(e.target.value)
              dropPreview()
            }}
            placeholder={t('repair.stream_sweep.path')}
            className="w-80 max-w-full rounded border border-border bg-page px-2 py-1 text-xs"
          />
        )}
        <button
          onClick={() => load.request(0)}
          disabled={!scopeReady || load.isPending || running}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {load.isPending ? t('repair.stream_sweep.previewing') : t('repair.stream_sweep.preview')}
        </button>
      </div>

      <div className="space-y-1.5 text-xs">
        <label className="flex items-center gap-2 text-foreground">
          <input type="checkbox" checked={extract} onChange={(e) => setExtract(e.target.checked)} />
          {t('repair.stream_sweep.extract')}
        </label>
        {extract && !allowExtract && (
          <p className="text-[11px] text-warning ml-6">{t('repair.stream_sweep.extract_off_hint')}</p>
        )}
        <label className={`flex items-center gap-2 ${allowRemove ? 'text-foreground' : 'text-muted'}`}>
          <input
            type="checkbox"
            checked={doRemove}
            disabled={!allowRemove}
            onChange={(e) => setRemove(e.target.checked)}
          />
          {t('repair.stream_sweep.remove')}
        </label>
        {!allowRemove && (
          <p className="text-[11px] text-muted ml-6">{t('repair.stream_sweep.remove_off_hint')}</p>
        )}
      </div>

      {load.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.stream_sweep.preview_failed')}
        </p>
      )}

      {preview && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
            {(Object.keys(preview.counts) as (keyof typeof preview.counts)[]).map((a) => (
              <span key={a}>
                {t(`repair.stream_sweep.action.${a}`)}: <span className="text-foreground">{preview.counts[a]}</span>
              </span>
            ))}
          </div>
          <p className="text-[11px] text-muted">
            {t('repair.stream_sweep.videos_shown', {
              shown: preview.videos.length,
              total: preview.total_videos,
            })}
          </p>
          <StreamSweepTracks rows={rows} />
          {preview.next_offset !== null && (
            <button
              onClick={() => load.request(preview.next_offset as number)}
              disabled={load.isPending || running}
              className="rounded px-3 py-1 text-[11px] font-medium border border-border disabled:opacity-50"
            >
              {t('repair.stream_sweep.more')}
            </button>
          )}
        </div>
      )}

      <div className="flex items-center gap-2">
        <button
          onClick={() => start.mutate(true)}
          disabled={!canRun}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {t('repair.stream_sweep.dry_run')}
        </button>
        <button
          onClick={() => setConfirming(true)}
          disabled={!canRun || count === 0 || blocked || !preview}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50 bg-accent"
        >
          {t('repair.stream_sweep.run')}
        </button>
        {running && (
          <button
            disabled={stop.isPending}
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.stream_sweep.stop')}
          </button>
        )}
      </div>
      {running && stop.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.stop_failed')}</p>
      )}
      {startError && <p role="alert" className="text-[11px] text-error">{startError}</p>}

      {status && (running || status.done > 0) && (
        <div className="rounded-md border border-border bg-page p-3 space-y-2 text-xs">
          <div className="flex items-center gap-2">
            {running && <Loader2 size={13} className="animate-spin" />}
            <span className="text-foreground font-medium">
              {t('repair.stream_sweep.progress', { done: status.done, total: status.total })}
              {status.dry_run ? ` — ${t('repair.stream_sweep.dry_run')}` : ''}
            </span>
          </div>
          <div className="h-1.5 w-full rounded bg-border overflow-hidden">
            <div className="h-full rounded bg-accent" style={{ width: `${pct}%` }} />
          </div>
          <p className="text-[11px] text-muted">
            {t('repair.stream_sweep.stats', {
              extracted: status.extracted,
              removed: status.removed,
              kept: status.kept_unverified,
              skipped: status.skipped,
              failed: status.failed,
            })}
          </p>
          {status.error && <p className="text-[11px] text-error">{status.error}</p>}
          {!running && status.remaining > 0 && (
            <p className="text-[11px] text-warning">
              {t('repair.stream_sweep.remaining', { count: status.remaining })}
            </p>
          )}
          {status.dry_run && !running && status.done > 0 && (
            <div className="space-y-2 border-t border-border pt-2">
              <p className="text-foreground font-medium">{t('repair.stream_sweep.dry_run_plan')}</p>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
                {(Object.keys(status.planned ?? {}) as (keyof typeof status.planned)[]).map((a) => (
                  <span key={a}>
                    {t(`repair.stream_sweep.action.${a}`)}:{' '}
                    <span className="text-foreground">{status.planned[a]}</span>
                  </span>
                ))}
              </div>
              <p className="text-[11px] text-muted">
                {t('repair.stream_sweep.dry_run_plan_shown', { count: status.recent?.length ?? 0 })}
              </p>
              <StreamSweepTracks rows={dryRunRows} />
            </div>
          )}
        </div>
      )}

      {/* Removing tracks goes through the danger dialog; an extract-only run changes no track. */}
      <DangerConfirmDialog
        open={confirming && doRemove}
        title={t('repair.stream_sweep.confirm_title')}
        what={confirmMessage}
        examples={sweepExamples(preview?.videos ?? [], t)}
        busy={start.isPending}
        confirmLabel={t('repair.stream_sweep.confirm_button')}
        onConfirm={() => start.mutate(false)}
        onCancel={() => setConfirming(false)}
      />
      <ConfirmModal
        open={confirming && !doRemove}
        busy={start.isPending}
        title={t('repair.stream_sweep.confirm_title')}
        message={confirmMessage}
        confirmLabel={t('repair.stream_sweep.confirm_button')}
        onConfirm={() => start.mutate(false)}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
