import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { listEpisodeTracks } from '@/api/client'

interface Props {
  episodeId: number
  videoPath: string
  instance?: string | null
  value?: number
  onChange: (value?: number) => void
  disabled: boolean
  optional?: boolean
}

const textCodecs = new Set(['ass', 'ssa', 'srt', 'subrip', 'webvtt', 'mov_text', 'microdvd', 'text'])

export function ReferenceTrack({ episodeId, videoPath, instance, value, disabled, onChange, optional }: Props) {
  const { t } = useTranslation('library')
  const tracks = useQuery({
    queryKey: ['sync-tracks', instance ?? null, episodeId, videoPath],
    queryFn: async () => {
      const result = await listEpisodeTracks(episodeId, instance)
      if (result.video_path !== videoPath) throw Error('Video changed')
      return result.tracks.filter(tr => tr.codec_type === 'subtitle' && textCodecs.has(tr.codec))
    },
    retry: false,
    refetchOnWindowFocus: false,
  })
  if (tracks.isLoading) return <p role="status">{t('sync_job.loading')}</p>
  if (tracks.isError) return <p role="alert">{t('sync_job.tracks_error')}</p>
  if (!tracks.data?.length) return <p className="text-muted">{t('sync_job.no_text')}</p>
  return (
    <label className="flex flex-col gap-1 text-xs">
      {t('sync_job.reference_label')}
      <select value={value ?? ''} disabled={disabled}
        onChange={event => onChange(event.target.value ? Number(event.target.value) : undefined)}
        className="rounded border border-border bg-page px-2 py-1.5">
        <option value="">{t(optional ? 'sync_job.audio_only' : 'sync_job.choose')}</option>
        {tracks.data.map(tr => (
          <option key={tr.index} value={tr.index}>
            [{tr.index}] {tr.language} — {tr.codec.toUpperCase()}
            {tr.title ? ` (${tr.title})` : ''}{tr.forced ? ' · Forced' : ''}
          </option>
        ))}
      </select>
    </label>
  )
}
