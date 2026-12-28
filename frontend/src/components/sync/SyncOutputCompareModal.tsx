/**
 * SyncOutputCompareModal — non-destructive sync preview (V1.6 #4).
 *
 * Fetches candidate outputs from POST /tools/video-sync/compare (which never
 * overwrites the sidecar), shows the original timeline vs each engine's synced
 * timeline side by side, and lets the user keep the original or apply a chosen
 * engine. "Apply" runs the existing async sync job (POST /tools/video-sync).
 */
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useQuery, useMutation } from '@tanstack/react-query'
import { Loader2, AlertTriangle, Check, X, ArrowRight } from 'lucide-react'
import { syncCompare, startVideoSync } from '@/api/client'
import type { SyncCandidate } from '@/api/client'
import { ReferenceTrack } from './ReferenceTrack'
import { StudioLink } from '@/components/shared/StudioLink'
import { useSyncJob } from './useSyncJob'

interface Props {
  episodeId?: number
  instance?: string | null
  subtitlePath: string
  videoPath: string
  onClose: () => void
  onApplied: () => void
}

const MAX_ROWS = 200

function fmt(ms: number): string {
  const sign = ms < 0 ? '-' : ''
  const a = Math.abs(ms)
  const m = Math.floor(a / 60000)
  const s = Math.floor((a % 60000) / 1000)
  const cs = Math.floor((a % 1000) / 10)
  return `${sign}${m}:${String(s).padStart(2, '0')}.${String(cs).padStart(2, '0')}`
}

function delta(ms: number): string {
  return `${ms >= 0 ? '+' : ''}${(ms / 1000).toFixed(2)}s`
}

export function SyncOutputCompareModal({ episodeId, instance, subtitlePath, videoPath, onClose, onApplied }: Props) {
  const { t } = useTranslation('library')
  const fileName = subtitlePath.split(/[\\/]/).pop() ?? subtitlePath

  const runSync = useSyncJob()
  const [reference, setReference] = useState<number>()
  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: ['sync-compare', subtitlePath, videoPath, instance, reference],
    refetchOnWindowFocus: false,
    gcTime: 0,
    queryFn: () => syncCompare({ file_path: subtitlePath, video_path: videoPath, reference_track_index: reference }),
    retry: false,
    staleTime: 0,
  })

  const okCandidates = useMemo(
    () => (data?.candidates ?? []).filter((c): c is SyncCandidate & { cues: NonNullable<SyncCandidate['cues']> } => c.status === 'ok' && !!c.cues),
    [data],
  )
  const failed = (data?.candidates ?? []).filter((c) => c.status !== 'ok')

  const [selected, setSelected] = useState<'ffsubsync' | 'alass' | null>(null)
  const active = okCandidates.find((c) => c.engine === selected) ?? okCandidates[0] ?? null

  const apply = useMutation({
    mutationFn: (engine: 'ffsubsync' | 'alass') =>
      runSync(subtitlePath, () => startVideoSync({
        file_path: subtitlePath,
        video_path: videoPath,
        engine,
        preview_id: active?.preview_id,
        reference_track_index: engine === 'alass' ? reference : undefined,
      })),
    onSuccess: failure => {
      if (!failure) onApplied()
    },
  })

  const original = data?.original ?? []
  const rows = active ? Math.min(Math.max(original.length, active.cues.length), MAX_ROWS) : 0

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60"
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="sync-compare-title"
        className="w-full max-w-2xl rounded-lg flex flex-col max-h-[85vh] bg-surface border border-border"
      >
        <div className="flex items-center justify-between px-4 py-3 border-b border-border">
          <div>
            <h2 id="sync-compare-title" className="font-semibold text-sm text-foreground">
              {t('sync_compare.title')}
            </h2>
            <p className="text-[11px] text-muted truncate">{fileName}</p>
          </div>
          <button onClick={onClose} className="p-1 rounded text-muted" title={t('sync_compare.close')}>
            <X size={16} />
          </button>
        </div>

        <div className="px-4 py-3 overflow-auto">
          {episodeId != null && (
            <ReferenceTrack episodeId={episodeId} instance={instance} videoPath={videoPath}
              disabled={apply.isPending} optional value={reference}
              onChange={value => {
                setReference(value)
                setSelected(null)
                apply.reset()
              }} />
          )}
          {!apply.isPending && <StudioLink timing path={subtitlePath} video={videoPath} />}
          {apply.data && <p role="alert" className="text-xs text-error">{apply.data}</p>}
          {isLoading && (
            <div className="flex items-center gap-2 justify-center py-8 text-muted">
              <Loader2 size={16} className="animate-spin" /> {t('sync_compare.running')}
            </div>
          )}

          {(isError || failed.length > 0 || (data && !data.any_output)) && !isLoading && (
            <div className="flex items-start gap-2 py-4 text-warning">
              <AlertTriangle size={15} className="mt-0.5 shrink-0" />
              <div className="text-xs">
                {!data?.any_output && <p className="font-medium">{t('sync_compare.no_output')}</p>}
                {failed.map((c) => (
                  <p key={c.engine} className="text-[11px] mt-1">
                    {c.engine}: {t(`sync_compare.status_${c.status}`)}{c.error ? ` — ${c.error}` : ''}
                  </p>
                ))}
              </div>
            </div>
          )}

          {active && (
            <>
              {/* Engine selector (when more than one engine produced output) */}
              {okCandidates.length > 1 && (
                <div className="flex gap-1.5 mb-2">
                  {okCandidates.map((c) => (
                    <button
                      key={c.engine}
                      disabled={apply.isPending}
                      onClick={() => setSelected(c.engine)}
                      aria-pressed={c.engine === active.engine}
                      className="rounded border border-border bg-page px-2 py-1 text-[11px] font-medium text-secondary aria-pressed:border-accent-dim aria-pressed:bg-accent-bg aria-pressed:text-accent"
                    >
                      {c.engine}
                    </button>
                  ))}
                </div>
              )}

              <p className="text-[11px] text-muted mb-2">
                {t('sync_compare.shift_summary', {
                  engine: active.engine,
                  shift: active.shift_ms != null ? delta(active.shift_ms) : '—',
                })}
              </p>

              {/* Side-by-side cue table */}
              <div className="rounded border overflow-hidden border-border">
                <div className="grid grid-cols-[1fr_1fr] text-[10px] font-semibold uppercase bg-page text-muted">
                  <div className="px-2 py-1">{t('sync_compare.original')}</div>
                  <div className="px-2 py-1 border-l border-border">{t('sync_compare.synced', { engine: active.engine })}</div>
                </div>
                <div className="max-h-[40vh] overflow-y-auto">
                  {Array.from({ length: rows }, (_, i) => {
                    const o = original[i]
                    const s = active.cues[i]
                    return (
                      <div key={i} className="grid grid-cols-[1fr_1fr] text-[11px] border-t border-border">
                        <div className="px-2 py-1 text-secondary">
                          {o ? <><span className="font-mono">{fmt(o.start)}</span> <span className="opacity-60 truncate">{o.text}</span></> : ''}
                        </div>
                        <div className="px-2 py-1 flex items-center gap-1 border-l border-border text-foreground">
                          {s ? (
                            <>
                              <span className="font-mono">{fmt(s.start)}</span>
                              {o && s.start !== o.start && (
                                <span className="text-[9px] text-accent">
                                  <ArrowRight size={8} className="inline" />{delta(s.start - o.start)}
                                </span>
                              )}
                            </>
                          ) : ''}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
              {Math.max(original.length, active.cues.length) > MAX_ROWS && (
                <p className="text-[10px] text-muted mt-1">{t('sync_compare.truncated', { shown: MAX_ROWS })}</p>
              )}
            </>
          )}
        </div>

        <div className="flex justify-end gap-2 px-4 py-3 border-t border-border">
          <button onClick={onClose} className="rounded px-3 py-1.5 text-xs text-secondary border border-border">
            {t('sync_compare.keep_original')}
          </button>
          {active && (
            <button
              onClick={() => apply.mutate(active.engine)}
              disabled={apply.isPending || isFetching || !active.preview_id}
              className="flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-medium text-white bg-accent disabled:opacity-50"
            >
              {apply.isPending ? <Loader2 size={12} className="animate-spin" /> : <Check size={12} />}
              {t('sync_compare.apply', { engine: active.engine })}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}
