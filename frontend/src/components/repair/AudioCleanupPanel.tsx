/**
 * Clean up audio tracks: tracks of languages that are not on the keep list leave the container.
 *
 * Previewing is free (it probes one page of videos and writes nothing). A run is a dry run
 * first; the real run goes through the danger dialog with real examples and needs
 * "audio_cleanup_allow_remove" in the settings. One run takes up to RUN_LIMIT videos; the next
 * one resumes behind it, and the panel says how many are left.
 */
import { useState } from 'react'
import { useRepairPreview } from './useRepairPreview'
import { useTranslation } from 'react-i18next'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Loader2, Volume2 } from 'lucide-react'
import {
  cancelAudioCleanup,
  getAudioCleanupStatus,
  previewAudioCleanup,
  runAudioCleanup,
  type AudioPreview,
  type AudioScope,
} from '@/api/system/audioCleanup'
import { LanguageChipInput } from '@/components/settings/LanguageChipInput'
import { useUpdateConfig } from '@/hooks/useApi'
import { toast } from '@/components/shared/Toast'
import { DangerConfirmDialog } from '@/components/common/DangerConfirmDialog'
import { audioExamples } from '@/components/common/dangerExamples'
import { AudioCleanupTracks } from './AudioCleanupTracks'

const RUN_LIMIT = 500

type ScopeKind = AudioScope['scope']

function errorCode(err: unknown): string {
  const data = (err as { response?: { data?: { code?: string } } })?.response?.data
  return data?.code ?? ''
}

export function AudioCleanupPanel() {
  const { t } = useTranslation('common')
  const qc = useQueryClient()
  const updateConfig = useUpdateConfig()
  const [kind, setKind] = useState<ScopeKind>('all')
  const [seriesId, setSeriesId] = useState('')
  const [instance, setInstance] = useState('')
  const [path, setPath] = useState('')
  const [confirming, setConfirming] = useState(false)

  const scope: AudioScope = {
    scope: kind,
    ...(kind === 'series' ? { series_id: Number(seriesId), instance: instance || undefined } : {}),
    ...(kind === 'video' ? { path } : {}),
  }
  const seriesReady = seriesId !== '' && Number.isInteger(Number(seriesId))
  const scopeReady =
    kind === 'all' || (kind === 'series' && seriesReady) || (kind === 'video' && path !== '')

  const { data: status } = useQuery({
    queryKey: ['audio-cleanup-status'],
    queryFn: getAudioCleanupStatus,
    refetchInterval: (q) => (q.state.data?.running ? 2000 : false),
  })
  const load = useRepairPreview<AudioPreview>(
    (offset) => previewAudioCleanup(scope, offset),
    (prev, page) => ({
      ...page,
      videos: [...prev.videos, ...page.videos],
      counts: {
        keep: page.counts.keep + prev.counts.keep,
        remove: page.counts.remove + prev.counts.remove,
      },
    }),
  )
  const { preview } = load
  const running = status?.running ?? false
  const allowRemove = preview?.allow_remove ?? status?.allow_remove ?? false
  const keepLanguages = preview?.keep_languages ?? status?.keep_languages ?? []

  const start = useMutation({
    // resume: a run that stopped at its limit goes on where it ended.
    mutationFn: (dry_run: boolean) =>
      runAudioCleanup(scope, { dry_run, limit: RUN_LIMIT, resume: true }),
    onSuccess: (_, dryRun) => {
      if (!dryRun) load.clear()
      return qc.invalidateQueries({ queryKey: ['audio-cleanup-status'] })
    },
    onSettled: () => setConfirming(false),
  })

  const stop = useMutation({ mutationFn: cancelAudioCleanup })

  const rows = (preview?.videos ?? []).flatMap((v) =>
    v.tracks.map((track) => ({ video: v.video, track })),
  )
  const canRun = scopeReady && !running && !start.isPending && !load.isPending && !updateConfig.isPending
  const count = preview?.total_videos ?? 0
  const confirmMessage = t(
    count > 1 ? 'repair.audio_cleanup.confirm_batch' : 'repair.audio_cleanup.confirm_message',
    {
      remove: preview?.counts.remove ?? 0,
      videos: Math.min(count, RUN_LIMIT),
      ...(count > 1 && {
        shown: preview?.videos.length ?? 0,
        scope: t(`repair.audio_cleanup.scope_${kind}`),
      }),
    },
  )
  const maxProgress = status && status.total > 0 ? status.total : 1

  // A preview belongs to the scope it was made for: any change of it drops the plan.
  const dropPreview = () => {
    setConfirming(false)
    load.clear()
  }
  // The keep list is a setting of the whole app (also on the automation page); the plan
  // made with the old list is void once it changes.
  const saveKeepLanguages = (codes: string[]) =>
    updateConfig.mutate(
      { audio_cleanup_keep_languages: codes },
      {
        onSuccess: () => {
          dropPreview()
          qc.invalidateQueries({ queryKey: ['audio-cleanup-status'] })
        },
        onError: () => toast(t('repair.audio_cleanup.keep_save_failed'), 'error'),
      },
    )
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
    startError =
      code === 'busy'
        ? t('repair.audio_cleanup.busy')
        : code === 'remove_disabled'
          ? t('repair.audio_cleanup.refused')
          : t('repair.audio_cleanup.failed')
  }

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <div className="flex items-start gap-2">
        <Volume2 size={16} className="mt-0.5 shrink-0 text-warning" />
        <div>
          <h3 className="text-sm font-semibold text-foreground">{t('repair.audio_cleanup.title')}</h3>
          <details className="text-xs text-muted mt-1"><summary className="cursor-pointer">{t('studio.roleDetails')}</summary><p className="text-xs text-muted mt-1">{t('repair.audio_cleanup.intro')}</p></details>
        </div>
      </div>

      <div className="space-y-1" data-testid="audio-keep-list">
        <p className="m-0 text-xs text-muted">{t('repair.audio_cleanup.keep_list')}</p>
        <LanguageChipInput value={keepLanguages} onChange={saveKeepLanguages} />
        <p className="m-0 text-[11px] text-muted">
          {keepLanguages.length === 0 ? `${t('repair.audio_cleanup.keep_list_empty')}. ` : ''}
          {t('repair.audio_cleanup.keep_list_hint')}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <label className="text-xs text-muted">{t('repair.audio_cleanup.scope')}</label>
        <select
          value={kind}
          onChange={(e) => changeScope(e.target.value as ScopeKind)}
          className="rounded border border-border bg-page px-2 py-1 text-xs"
        >
          <option value="all">{t('repair.audio_cleanup.scope_all')}</option>
          <option value="series">{t('repair.audio_cleanup.scope_series')}</option>
          <option value="video">{t('repair.audio_cleanup.scope_video')}</option>
        </select>
        {kind === 'series' && (
          <>
            <input
              value={seriesId}
              onChange={(e) => {
                setSeriesId(e.target.value)
                dropPreview()
              }}
              placeholder={t('repair.audio_cleanup.series_id')}
              className="w-28 rounded border border-border bg-page px-2 py-1 text-xs"
            />
            <input
              value={instance}
              onChange={(e) => {
                setInstance(e.target.value)
                dropPreview()
              }}
              placeholder={t('repair.audio_cleanup.instance')}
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
            placeholder={t('repair.audio_cleanup.path')}
            className="w-80 max-w-full rounded border border-border bg-page px-2 py-1 text-xs"
          />
        )}
        <button
          onClick={() => load.request(0)}
          disabled={!scopeReady || load.isPending || running || updateConfig.isPending}
          className="rounded px-3 py-1.5 text-xs font-medium border border-border disabled:opacity-50"
        >
          {load.isPending ? t('repair.audio_cleanup.previewing') : t('repair.audio_cleanup.preview')}
        </button>
      </div>

      {!allowRemove && (
        <p className="text-[11px] text-muted">{t('repair.audio_cleanup.remove_off_hint')}</p>
      )}

      {load.isError && (
        <p role="alert" className="text-[11px] text-error">
          {t('repair.audio_cleanup.preview_failed')}
        </p>
      )}

      {preview && (
        <div className="rounded-md border border-border bg-page p-3 text-xs space-y-2">
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
            {(['keep', 'remove'] as const).map((a) => (
              <span key={a}>
                {t(`repair.audio_cleanup.action.${a}`)}:{' '}
                <span className="text-foreground">{preview.counts[a]}</span>
              </span>
            ))}
          </div>
          <p className="text-[11px] text-muted">
            {t('repair.audio_cleanup.videos_shown', {
              shown: preview.videos.length,
              total: preview.total_videos,
            })}
          </p>
          <AudioCleanupTracks rows={rows} />
          {preview.next_offset !== null && (
            <button
              onClick={() => load.request(preview.next_offset as number)}
              disabled={load.isPending || updateConfig.isPending || running}
              className="rounded px-3 py-1 text-[11px] font-medium border border-border disabled:opacity-50"
            >
              {t('repair.audio_cleanup.more')}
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
          {t('repair.audio_cleanup.dry_run')}
        </button>
        <button
          onClick={() => setConfirming(true)}
          disabled={!canRun || count === 0 || !preview || !allowRemove}
          className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50 bg-accent"
        >
          {t('repair.audio_cleanup.run')}
        </button>
        {running && (
          <button
            disabled={stop.isPending}
            onClick={() => stop.mutate()}
            className="rounded px-3 py-1.5 text-xs font-medium border border-border"
          >
            {t('repair.audio_cleanup.stop')}
          </button>
        )}
      </div>
      {running && stop.isError && (
        <p role="alert" className="text-[11px] text-error">{t('repair.stop_failed')}</p>
      )}
      {startError && (
        <p role="alert" className="text-[11px] text-error">
          {startError}
        </p>
      )}

      {status && (running || status.done > 0) && (
        <div className="rounded-md border border-border bg-page p-3 space-y-2 text-xs">
          <div className="flex items-center gap-2">
            {running && <Loader2 size={13} className="animate-spin" />}
            <span className="text-foreground font-medium">
              {t('repair.audio_cleanup.progress', { done: status.done, total: status.total })}
              {status.dry_run ? ` — ${t('repair.audio_cleanup.dry_run')}` : ''}
            </span>
          </div>
          <progress
            value={status.done}
            max={maxProgress}
            className="block h-1.5 w-full overflow-hidden rounded bg-border accent-accent"
          />
          <p className="text-[11px] text-muted">
            {t('repair.audio_cleanup.stats', {
              removed: status.removed,
              skipped: status.skipped,
              failed: status.failed,
            })}
          </p>
          {status.error && <p className="text-[11px] text-error">{status.error}</p>}
          {!running && status.remaining > 0 && (
            <p className="text-[11px] text-warning">
              {t('repair.audio_cleanup.remaining', { count: status.remaining })}
            </p>
          )}
          {status.dry_run && !running && status.done > 0 && (
            <div className="space-y-2 border-t border-border pt-2">
              <p className="text-foreground font-medium">{t('repair.audio_cleanup.dry_run_plan')}</p>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-muted">
                {(['keep', 'remove'] as const).map((a) => (
                  <span key={a}>
                    {t(`repair.audio_cleanup.action.${a}`)}:{' '}
                    <span className="text-foreground">{status.planned?.[a] ?? 0}</span>
                  </span>
                ))}
              </div>
              <p className="text-[11px] text-muted">
                {t('repair.audio_cleanup.dry_run_plan_shown', { count: status.recent?.length ?? 0 })}
              </p>
              <AudioCleanupTracks rows={dryRunRows} />
            </div>
          )}
        </div>
      )}

      <DangerConfirmDialog
        open={confirming}
        title={t('repair.audio_cleanup.confirm_title')}
        what={confirmMessage}
        examples={audioExamples(preview?.videos ?? [], t)}
        busy={start.isPending}
        confirmLabel={t('repair.audio_cleanup.confirm_button')}
        onConfirm={() => start.mutate(false)}
        onCancel={() => setConfirming(false)}
      />
    </div>
  )
}
