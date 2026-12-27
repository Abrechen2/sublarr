/**
 * SyncModal — AI-based subtitle sync using ffsubsync (speech detection) or alass (reference track).
 *
 * Starts an async job via POST /tools/video-sync, then polls the job status every 1.5s
 * until the job completes or fails. Supports alass with track selection from the embedded
 * track list of the episode.
 */

import { useState, useEffect, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { X, Loader2, Check, AlertTriangle, Download } from 'lucide-react'
import { getSyncEngines, startVideoSync, getSyncJobStatus, listEpisodeTracks, installSyncEngine } from '@/api/client'
import type { Track } from '@/lib/types'

interface SyncModalProps {
  episodeId: number
  subtitlePath: string
  videoPath: string
  onClose: () => void
  onComplete: () => void
}

type JobStatus = 'idle' | 'starting' | 'queued' | 'running' | 'completed' | 'failed'

export function SyncModal({ episodeId, subtitlePath, videoPath, onClose, onComplete }: SyncModalProps) {
  const { t: tText } = useTranslation('common')
  const { t } = useTranslation('common')
  const [engines, setEngines] = useState<Record<string, boolean>>({})
  const [engine, setEngine] = useState<'ffsubsync' | 'alass'>('ffsubsync')
  const [tracks, setTracks] = useState<Track[]>([])
  const [refTrackIdx, setRefTrackIdx] = useState<number | undefined>()
  const [jobId, setJobId] = useState<string | null>(null)
  const [status, setStatus] = useState<JobStatus>('idle')
  const [shiftMs, setShiftMs] = useState<number | undefined>()
  const [error, setError] = useState<string | null>(null)
  const [installing, setInstalling] = useState<string | null>(null)

  const fileName = subtitlePath.split(/[\\/]/).pop() ?? subtitlePath

  // Load engines on mount
  useEffect(() => {
    void getSyncEngines().then(setEngines).catch(() => {})
  }, [])

  // Load subtitle tracks when alass is selected (for reference track picker).
  // Tracks default to [] and refTrackIdx to undefined, so no synchronous reset needed.
  useEffect(() => {
    if (engine !== 'alass') return
    void listEpisodeTracks(episodeId).then((r) => {
      setTracks(r.tracks.filter((t) => t.codec_type === 'subtitle'))
      setRefTrackIdx(undefined)
    }).catch(() => {})
  }, [engine, episodeId])

  // Poll job status
  useEffect(() => {
    if (!jobId || status === 'completed' || status === 'failed') return
    const interval = setInterval(() => {
      void getSyncJobStatus(jobId).then((r) => {
        setStatus(r.status as JobStatus)
        if (r.result && typeof r.result === 'object' && 'shift_ms' in r.result) {
          setShiftMs(r.result.shift_ms as number)
        }
        if (r.error) setError(r.error)
        if (r.status === 'completed') onComplete()
      }).catch(() => {})
    }, 1500)
    return () => clearInterval(interval)
  }, [jobId, status, onComplete])

  const handleStart = useCallback(async () => {
    setError(null)
    setStatus('starting')
    try {
      const r = await startVideoSync({
        file_path: subtitlePath,
        video_path: videoPath,
        engine,
        reference_track_index: engine === 'alass' ? refTrackIdx : undefined,
      })
      setJobId(r.job_id)
      setStatus('queued')
    } catch (e: unknown) {
      const msg =
        e && typeof e === 'object' && 'response' in e
          ? ((e as { response?: { data?: { error?: string } } }).response?.data?.error ?? t('sync_modal.start_failed'))
          : t('sync_modal.start_failed')
      setError(msg)
      setStatus('idle')
    }
  }, [subtitlePath, videoPath, engine, refTrackIdx, t])

  const handleInstall = useCallback(async (eng: 'ffsubsync' | 'alass') => {
    setInstalling(eng)
    setError(null)
    try {
      await installSyncEngine(eng)
      const updated = await getSyncEngines()
      setEngines(updated)
    } catch (e: unknown) {
      const msg = e && typeof e === 'object' && 'response' in e
        ? ((e as { response?: { data?: { error?: string } } }).response?.data?.error ?? t('sync_modal.install_failed'))
        : t('sync_modal.install_failed')
      setError(msg)
    } finally {
      setInstalling(null)
    }
  }, [t])

  const isRunning = status === 'starting' || status === 'queued' || status === 'running'
  const canStart = status === 'idle' && engines[engine] !== false && !(engine === 'alass' && refTrackIdx === undefined)

  const statusLabel: Record<JobStatus, string> = {
    idle: '',
    starting: t('sync_modal.status_starting'),
    queued: t('sync_modal.status_queued'),
    running: t('sync_modal.status_running'),
    completed: t('sync_modal.status_completed'),
    failed: t('sync_modal.status_failed'),
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center"
      style={{ backgroundColor: 'rgba(0,0,0,0.65)' }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="sync-modal-title"
        className="w-full max-w-md mx-4 rounded-lg overflow-hidden flex flex-col"
        style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}
      >
        {/* Header */}
        <div
          className="flex items-center justify-between px-4 py-3"
          style={{ borderBottom: '1px solid var(--border)', backgroundColor: 'var(--bg-elevated)' }}
        >
          <div>
            <h2 id="sync-modal-title" className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              {t('sync_modal.title')}
            </h2>
            <p className="text-xs truncate max-w-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
              {fileName}
            </p>
          </div>
          <button
            autoFocus
            onClick={onClose}
            className="p-1.5 rounded transition-colors"
            style={{ color: 'var(--text-muted)' }}
            onMouseEnter={(e) => { e.currentTarget.style.color = 'var(--error)' }}
            onMouseLeave={(e) => { e.currentTarget.style.color = 'var(--text-muted)' }}
          >
            <X size={16} />
          </button>
        </div>

        {/* Body */}
        <div className="px-4 py-4 space-y-4">
          {/* Engine selector */}
          <div>
            <p className="text-xs font-medium mb-2" style={{ color: 'var(--text-secondary)' }}>
              {tText('texts.syncModal.engine')}
            </p>
            <div className="flex gap-2">
              {(['ffsubsync', 'alass'] as const).map((e) => (
                <div key={e} className="flex-1 flex flex-col gap-1">
                  <button
                    onClick={() => setEngine(e)}
                    disabled={isRunning || engines[e] === false}
                    className="w-full px-3 py-2 rounded text-xs font-medium transition-colors"
                    style={{
                      backgroundColor: engine === e ? 'var(--accent-bg)' : 'var(--bg-primary)',
                      border: `1px solid ${engine === e ? 'var(--accent-dim)' : 'var(--border)'}`,
                      color: engine === e ? 'var(--accent)' : 'var(--text-secondary)',
                      opacity: engines[e] === false ? 0.4 : 1,
                    }}
                  >
                    {e}
                    {engines[e] === false && (
                      <span className="ml-1" style={{ color: 'var(--text-muted)' }}>{t('sync_modal.not_installed')}</span>
                    )}
                  </button>
                  {engines[e] === false && (
                    <button
                      onClick={() => void handleInstall(e)}
                      disabled={installing !== null}
                      className="w-full flex items-center justify-center gap-1 px-2 py-1.5 rounded text-xs transition-colors"
                      style={{
                        backgroundColor: 'var(--bg-primary)',
                        border: '1px solid var(--border)',
                        color: 'var(--accent)',
                        opacity: installing !== null ? 0.5 : 1,
                      }}
                    >
                      {installing === e
                        ? <Loader2 size={11} className="animate-spin" />
                        : <Download size={11} />}
                      {t('sync_modal.install')}
                    </button>
                  )}
                </div>
              ))}
            </div>
            <p className="text-xs mt-1.5" style={{ color: 'var(--text-muted)' }}>
              {engine === 'ffsubsync'
                ? t('sync_modal.engine_ffsubsync_desc')
                : t('sync_modal.engine_alass_desc')}
            </p>
          </div>

          {/* Reference track selector (alass only) */}
          {engine === 'alass' && (
            <div>
              <p className="text-xs font-medium mb-2" style={{ color: 'var(--text-secondary)' }}>
                {t('sync_modal.reference_track')}
              </p>
              {tracks.length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                  {t('sync_modal.no_tracks')}
                </p>
              ) : (
                <select
                  value={refTrackIdx ?? ''}
                  disabled={isRunning}
                  onChange={(e) => setRefTrackIdx(e.target.value ? Number(e.target.value) : undefined)}
                  className="w-full px-3 py-2 rounded text-sm"
                  style={{
                    backgroundColor: 'var(--bg-primary)',
                    border: '1px solid var(--border)',
                    color: 'var(--text-primary)',
                  }}
                >
                  <option value="">{t('sync_modal.select_track')}</option>
                  {tracks.map((tr) => (
                    <option key={tr.index} value={tr.index}>
                      [{tr.index}] {tr.language} — {tr.codec.toUpperCase()}
                      {tr.title ? ` (${tr.title})` : ''}
                      {tr.forced ? t('sync_modal.forced_suffix') : ''}
                    </option>
                  ))}
                </select>
              )}
            </div>
          )}

          {/* Status / result */}
          {status !== 'idle' && (
            <div
              className="flex items-center gap-2 px-3 py-2 rounded text-xs"
              style={{
                backgroundColor: status === 'completed'
                  ? 'var(--success-bg)'
                  : status === 'failed'
                    ? 'var(--error-bg)'
                    : 'var(--bg-primary)',
                border: '1px solid var(--border)',
                color: status === 'completed'
                  ? 'var(--success)'
                  : status === 'failed'
                    ? 'var(--error)'
                    : 'var(--text-secondary)',
              }}
            >
              {isRunning && <Loader2 size={12} className="animate-spin shrink-0" />}
              {status === 'completed' && <Check size={12} className="shrink-0" />}
              {status === 'failed' && <AlertTriangle size={12} className="shrink-0" />}
              <span>
                {statusLabel[status]}
                {status === 'completed' && shiftMs !== undefined && ` — ${t('sync_modal.shift', { value: `${shiftMs > 0 ? '+' : ''}${shiftMs}` })}`}
              </span>
            </div>
          )}

          {error && (
            <p className="text-xs px-1" style={{ color: 'var(--error)' }}>
              {error}
            </p>
          )}
        </div>

        {/* Footer */}
        <div
          className="flex justify-end gap-2 px-4 py-3"
          style={{ borderTop: '1px solid var(--border)' }}
        >
          <button
            onClick={onClose}
            className="px-4 py-2 rounded text-sm transition-colors"
            style={{ color: 'var(--text-muted)' }}
            onMouseEnter={(e) => { e.currentTarget.style.color = 'var(--text-primary)' }}
            onMouseLeave={(e) => { e.currentTarget.style.color = 'var(--text-muted)' }}
          >
            {t('sync_modal.close')}
          </button>
          <button
            onClick={() => void handleStart()}
            disabled={!canStart || isRunning}
            className="flex items-center gap-2 px-4 py-2 rounded text-sm font-medium text-white transition-opacity"
            style={{
              backgroundColor: 'var(--accent)',
              opacity: canStart && !isRunning ? 1 : 0.4,
            }}
          >
            {isRunning && <Loader2 size={14} className="animate-spin" />}
            {isRunning ? t('sync_modal.status_running') : t('sync_modal.start')}
          </button>
        </div>
      </div>
    </div>
  )
}
