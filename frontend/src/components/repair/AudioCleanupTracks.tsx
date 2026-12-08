/**
 * The per-track plan of the audio cleanup, shared by the preview and the dry run.
 * The backend reports why a track stays or goes as a code; an unknown code is shown as it came.
 */
import { useTranslation } from 'react-i18next'
import type { AudioTrack } from '@/api/system/audioCleanup'

const ROWS_SHOWN = 200

export interface AudioRow {
  video: string
  track: AudioTrack
}

export function AudioCleanupTracks({ rows }: { rows: AudioRow[] }) {
  const { t } = useTranslation('common')
  if (rows.length === 0) return <p className="text-muted">{t('repair.audio_cleanup.none')}</p>
  return (
    <div className="max-h-64 overflow-auto">
      <table className="w-full text-left">
        <thead className="text-muted">
          <tr>
            <th className="pr-3 font-medium">{t('repair.audio_cleanup.col_video')}</th>
            <th className="pr-3 font-medium">{t('repair.audio_cleanup.col_track')}</th>
            <th className="pr-3 font-medium">{t('repair.audio_cleanup.col_language')}</th>
            <th className="pr-3 font-medium">{t('repair.audio_cleanup.col_action')}</th>
            <th className="font-medium">{t('repair.audio_cleanup.col_reason')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, ROWS_SHOWN).map(({ video, track }, i, shown) => (
            <tr key={`${video}:${track.stream_index}`} className="align-top">
              <td className="pr-3 break-all text-foreground">
                {i > 0 && shown[i - 1].video === video ? '' : video.split('/').pop()}
              </td>
              <td className="pr-3">
                #{track.stream_index} {track.codec}
                {track.channels > 0 ? ` ${track.channels}ch` : ''}
              </td>
              <td className="pr-3">{track.language || track.raw_language}</td>
              <td className={`pr-3 ${track.action === 'remove' ? 'text-error' : ''}`}>
                {t(`repair.audio_cleanup.action.${track.action}`)}
              </td>
              <td className="text-muted">
                {t(`repair.audio_cleanup.reason.${track.reason}`, { defaultValue: track.reason })}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
