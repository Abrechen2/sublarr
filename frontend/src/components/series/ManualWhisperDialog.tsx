import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient, skipToken } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Download, Loader2, X } from 'lucide-react'
import {
  getSeriesAudioPref, getWhisperBackendConfig, getWhisperConfig, getWhisperJob,
  listEpisodeTracks, submitWhisperJobWithTrack,
} from '@/api/client'
import { useSupportedLanguages } from '@/hooks/system/core'
import type { EpisodeInfo, WhisperJob } from '@/lib/types'
import { normLang } from './seriesUtils'

interface Props {
  episode: EpisodeInfo
  seriesId: number | null
  instance?: string | null
  onClose: () => void
}

interface Receipt {
  id: string
  language: string
}

const ongoing = new Set(['queued', 'extracting', 'loading', 'transcribing', 'saving'])
const primary = 'inline-flex items-center gap-2 rounded bg-accent px-3 py-2 text-sm text-white disabled:opacity-50'
const field = 'w-full rounded border border-border bg-page px-2 py-2 text-sm text-foreground'

function spokenCode(tag: string) {
  const base = normLang((tag || '').trim().split(/[-_]/)[0])
  try {
    return new Intl.Locale(base).language || ''
  } catch {
    return ''
  }
}

async function destination() {
  const config = await getWhisperConfig()
  if (!config.whisper_enabled) return null
  const backend = config.whisper_backend
  if (backend === 'faster_whisper') return { backend, origin: '', path: '' }
  if (backend !== 'subgen') throw Error('unavailable')
  const { endpoint } = await getWhisperBackendConfig(backend)
  const url = new URL(endpoint || 'http://subgen:9000')
  if (!['http:', 'https:'].includes(url.protocol)) throw Error('unavailable')
  return { backend, origin: url.origin, path: url.pathname }
}

function download(file: string, language: string, srt: string) {
  const link = document.createElement('a')
  link.download = file.replace(/\.[^.]+$/, '') + '.' + language + '.srt'
  const url = URL.createObjectURL(new Blob([srt], { type: 'application/x-subrip;charset=utf-8' }))
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Result({ receipt, file, reset }: { receipt: Receipt; file: string; reset: () => void }) {
  const { t } = useTranslation('library')
  const job = useQuery<WhisperJob>({
    queryKey: ['whisper-job', receipt.id],
    queryFn: () => getWhisperJob(receipt.id),
    retry: 1,
    gcTime: 0,
    refetchInterval: query => query.state.status !== 'error' && ongoing.has(query.state.data?.status ?? '') ? 2500 : false,
  })
  const data = job.data
  if (job.isLoading) return <p role="status">{t('manual_whisper.loading')}</p>
  if (job.isError || !data || (!ongoing.has(data.status) && !['completed', 'failed', 'cancelled'].includes(data.status))) {
    return <>
      <p role="alert" className="text-error">{t('manual_whisper.unknown')}</p>
      <button onClick={() => void job.refetch()} disabled={job.isFetching}>{t('manual_whisper.refresh')}</button>
      <button onClick={reset} className="ml-3 text-secondary">{t('manual_whisper.reset')}</button>
    </>
  }
  if (ongoing.has(data.status)) {
    const percent = Math.max(0, Math.min(100, Math.round(100 * (data.progress || 0))))
    return <div className="space-y-2">
      <div role="status" className="flex items-center justify-between">
        <span>{t(`manual_whisper.${data.status}`)}</span><span>{percent}%</span>
      </div>
      <progress aria-label={t('manual_whisper.progress')} value={percent} max={100} className="w-full accent-accent" />
      <p className="text-xs text-muted">{t('manual_whisper.resume')}</p>
    </div>
  }
  const done = data.status === 'completed' && data.srt_content?.trim() && !data.error
  return <div className="space-y-3">
    {done ? (
      <button className={primary} onClick={() => download(file, receipt.language, data.srt_content)}>
        <Download size={15}/>{t('manual_whisper.download')}
      </button>
    ) : (
      <p role="alert" className="text-error">
        {t(data.status === 'cancelled' ? 'manual_whisper.cancelled' : 'manual_whisper.failed')}
      </p>
    )}
    <button className="block text-xs text-secondary hover:text-accent" onClick={reset}>
      {t('manual_whisper.reset')}
    </button>
  </div>
}

function Setup({ episode, seriesId, instance, onStart }: Omit<Props, 'onClose'> & { onStart: (job: Receipt) => void }) {
  const { t } = useTranslation('library')
  const [picked, pick] = useState<number>()
  const [spoken, choose] = useState<string>()
  const [approved, approve] = useState(false)
  const languages = useSupportedLanguages()
  const options = useQuery({
    queryKey: ['manual-transcription', instance, seriesId, episode.id, episode.file_path],
    queryFn: async () => {
      const service = await destination()
      if (!service) return null
      const [media, preference] = await Promise.all([
        listEpisodeTracks(episode.id, instance),
        seriesId == null ? null : getSeriesAudioPref(seriesId, instance).catch(() => null),
      ])
      if (media.video_path !== episode.file_path) throw Error('changed')
      const audio = media.tracks.filter(item => item.codec_type === 'audio')
      const preferred = audio.find(item => item.sub_index === preference?.preferred_audio_track_index)
      return { audio, service, preferred: preferred ?? audio.find(item => item.default) ?? audio[0] }
    },
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })
  const { audio = [], service, preferred } = options.data ?? {}
  const track = audio.find(item => item.sub_index === picked) ?? preferred
  const tag = spokenCode(track?.language ?? '')
  const tagged = languages.data?.some(item => item.code === tag) ? tag : ''
  const language = spoken ?? tagged
  const mismatch = !!tagged && language !== tagged
  const submit = useMutation({
    mutationFn: async () => {
      if (!service || !track || !language || mismatch || (service.origin && !approved)) throw Error('invalid')
      // Recheck the audio destination just before submitting. Only the server
      // chooses the actual endpoint. Never send endpoint credentials.
      const current = await destination()
      if (!current || current.backend !== service.backend || current.origin !== service.origin || current.path !== service.path) {
        throw Error('changed')
      }
      const result = await submitWhisperJobWithTrack({
        file_path: episode.file_path,
        language,
        audio_track_index: track.sub_index,
        backend: service.backend,
        confirm_language: !tagged,
      })
      if (!result.job_id) throw Error('missing')
      onStart({ id: result.job_id, language })
    },
  })
  const settings = <Link to="/settings/providers/transcription" className="text-accent">{t('manual_whisper.settings')}</Link>
  if (options.isLoading || languages.isLoading) return <p role="status">{t('manual_whisper.loading')}</p>
  if (options.isError || languages.isError) return <><p role="alert">{t('manual_whisper.load_error')}</p>{settings}</>
  if (!service) return <><p>{t('manual_whisper.disabled')}</p>{settings}</>
  if (!track) return <p role="alert">{t('manual_whisper.no_audio')}</p>
  const changed = submit.error?.message === 'changed' || (submit.error as { response?: { status?: number } })?.response?.status === 409
  return (
    <fieldset disabled={submit.isPending} className="min-w-0 space-y-3">
      <label className="block space-y-1">
        <span>{t('manual_whisper.track')}</span>
        <select className={field} value={track.sub_index} onChange={event => {
          pick(Number(event.target.value))
          choose(undefined)
          approve(false)
          submit.reset()
        }}>
          {audio.map(item => (
            <option key={item.sub_index} value={item.sub_index}>
              #{item.sub_index + 1} · {item.language || 'und'} · {item.codec} {item.title}
            </option>
          ))}
        </select>
      </label>
      <label className="block space-y-1">
        <span>{t('manual_whisper.language')}</span>
        <select className={field} value={language} onChange={event => {
          choose(event.target.value)
          approve(false)
        }}>
          <option value="">{t('manual_whisper.choose')}</option>
          {languages.data?.map(item => <option key={item.code} value={item.code}>{item.name}</option>)}
        </select>
      </label>
      {!tagged && <p className="text-xs text-muted">{t('manual_whisper.untagged')}</p>}
      {mismatch && <p role="alert" className="text-error">{t('manual_whisper.mismatch')}</p>}
      {service.origin ? (
        <label className="flex items-start gap-2 text-xs">
          <input type="checkbox" className="mt-0.5" checked={approved} onChange={e => approve(e.target.checked)} />
          <span>{t('manual_whisper.consent', { host: service.origin })}</span>
        </label>
      ) : <p className="text-xs text-muted">{t('manual_whisper.local')}</p>}
      {submit.isError && <p role="alert" className="text-error">
        {t(changed ? 'manual_whisper.changed' : 'manual_whisper.start_failed')}
      </p>}
      <button className={primary} onClick={() => submit.mutate()}
        disabled={submit.isPending || changed || !language || mismatch || (!!service.origin && !approved)}>
        {submit.isPending && <Loader2 className="animate-spin" size={14} />}
        {t('manual_whisper.start')}
      </button>
    </fieldset>
  )
}

export default function ManualWhisperDialog({ onClose, ...props }: Props) {
  const { t } = useTranslation('library')
  const client = useQueryClient()
  const dialog = useRef<HTMLDialogElement>(null)
  const { episode, instance } = props
  const file = episode.file_path.split(/[\\/]/).pop() || 'subtitle'
  // Keep only the job id and spoken language when closed, never transcript text.
  const key = ['manual-whisper-receipt', instance, episode.id, episode.file_path]
  const { data: receipt } = useQuery<Receipt | null>({ queryKey: key, queryFn: skipToken, gcTime: 24 * 3600_000 })
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  return (
    <dialog ref={dialog} onCancel={onClose} aria-labelledby="manual-whisper-title"
      className="m-auto w-[min(94vw,28rem)] space-y-4 rounded-lg border border-border bg-surface p-5 text-sm text-foreground shadow-lg backdrop:bg-black/60">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="manual-whisper-title" className="font-semibold">{t('manual_whisper.title')}</h2>
          <p className="truncate text-xs text-muted" title={file}>{file}</p>
        </div>
        <button aria-label={t('manual_whisper.close')} onClick={onClose}><X size={17} /></button>
      </div>
      <p className="text-xs text-secondary">{t('manual_whisper.download_only')}</p>
      {receipt
        ? <Result receipt={receipt} file={file} reset={() => client.setQueryData(key, null)} />
        : <Setup {...props} onStart={job => client.setQueryData(key, job)} />}
    </dialog>
  )
}
