import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery } from '@tanstack/react-query'
import { X, Loader2, Download } from 'lucide-react'
import { getSyncEngines, startVideoSync, installSyncEngine } from '@/api/client'
import { ReferenceTrack } from './ReferenceTrack'
import { StudioLink } from '@/components/shared/StudioLink'
import { useSyncJob } from './useSyncJob'

interface SyncModalProps {
  episodeId: number
  instance?: string | null
  subtitlePath: string
  videoPath: string
  onClose: () => void
  onComplete: () => void
}

type Engine = 'ffsubsync' | 'alass'

export function SyncModal({ episodeId, instance, subtitlePath, videoPath, onClose, onComplete }: SyncModalProps) {
  const { t } = useTranslation('common')
  const { t: library } = useTranslation('library')
  const [engine, setEngine] = useState<Engine>('ffsubsync')
  const [refTrackIdx, setRefTrackIdx] = useState<number>()
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [installing, setInstalling] = useState<Engine>()
  const run = useSyncJob()
  const engines = useQuery({
    queryKey: ['sync-engines'],
    queryFn: () => getSyncEngines(),
    retry: false,
  })
  const canStart = engines.data?.[engine] && !busy && !installing && (engine !== 'alass' || refTrackIdx !== undefined)

  async function start() {
    if (!canStart) return
    setError(null)
    setBusy(true)
    const failure = await run(subtitlePath, () => startVideoSync({
      file_path: subtitlePath,
      video_path: videoPath,
      engine,
      reference_track_index: engine === 'alass' ? refTrackIdx : undefined,
    }))
    setBusy(false)
    if (failure) setError(failure)
    else onComplete()
  }

  async function install(name: Engine) {
    setInstalling(name)
    setError(null)
    try {
      const result = await installSyncEngine(name)
      if (!result.success) throw Error()
      await engines.refetch()
    } catch {
      setError(t('sync_modal.install_failed'))
    } finally {
      setInstalling(undefined)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/65"
      onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div role="dialog" aria-modal="true" aria-labelledby="sync-modal-title"
        className="mx-4 flex w-full max-w-md flex-col gap-4 rounded-lg border border-border bg-surface p-4 text-sm">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 id="sync-modal-title" className="font-semibold">{t('sync_modal.title')}</h2>
            <p className="truncate text-xs text-muted">{subtitlePath.split(/[\\/]/).pop()}</p>
          </div>
          <button autoFocus onClick={onClose} aria-label={t('sync_modal.close')} className="p-1 text-muted hover:text-error"><X size={16} /></button>
        </div>
        <fieldset disabled={busy || !!installing} className="space-y-2">
          <legend className="text-xs text-secondary">{t('texts.syncModal.engine')}</legend>
          <div className="flex gap-2">
            {(['ffsubsync', 'alass'] as const).map(name => (
              <div key={name} className="flex flex-1 flex-col gap-1">
                <button aria-pressed={name === engine} disabled={!engines.data?.[name]}
                  onClick={() => { setEngine(name); setError(null) }}
                  className="rounded border border-border px-2 py-2 text-xs aria-pressed:border-accent aria-pressed:bg-accent-bg aria-pressed:text-accent disabled:opacity-50">
                  {name}
                </button>
                {engines.data?.[name] === false && (
                  <button className="flex items-center justify-center gap-1 text-xs text-accent" onClick={() => void install(name)}>
                    <Download size={12} />{installing === name ? library('sync_job.installing') : t('sync_modal.install')}
                  </button>
                )}
              </div>
            ))}
          </div>
          <p className="text-xs text-muted">{t(engine === 'alass' ? 'sync_modal.engine_alass_desc' : 'sync_modal.engine_ffsubsync_desc')}</p>
          {engine === 'alass' && <ReferenceTrack episodeId={episodeId} instance={instance} videoPath={videoPath}
            value={refTrackIdx} onChange={setRefTrackIdx} disabled={busy} />}
        </fieldset>
        {!busy && <StudioLink timing path={subtitlePath} video={videoPath} />}
        {engines.isError && <p role="alert">{library('sync_job.engines_error')}</p>}
        {error && <p role="alert" className="text-xs text-error">{error}</p>}
        <div className="flex justify-end gap-2 text-sm">
          <button onClick={onClose} className="px-3 py-2 text-muted">{t('sync_modal.close')}</button>
          <button disabled={!canStart} onClick={() => void start()}
            className="flex items-center gap-2 rounded bg-accent px-3 py-2 text-white disabled:opacity-50">
            {busy && <Loader2 size={12} className="animate-spin" />}
            {t(busy ? 'sync_modal.status_running' : 'sync_modal.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
