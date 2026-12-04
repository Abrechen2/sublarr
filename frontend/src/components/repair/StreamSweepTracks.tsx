/**
 * The per-track plan of the stream sweep, shared by the preview and the dry run.
 *
 * The backend reports why a track is extracted, removed, kept or skipped as a
 * code (`unwanted_language;extract_first`, `sidecar_incomplete:80/100`). The
 * code is translated here; an unknown one is shown as it came.
 */
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import type { SweepTrack } from '@/api/system/streamSweep'

const ROWS_SHOWN = 200

/** `a;b:detail` → the translated parts, joined. */
export function reasonLabel(t: TFunction, reason: string): string {
  return reason
    .split(';')
    .filter(Boolean)
    .map((part) => {
      const [code, ...rest] = part.split(':')
      return t(`repair.stream_sweep.reason.${code}`, { detail: rest.join(':'), defaultValue: part })
    })
    .join(' · ')
}

export interface SweepRow {
  video: string
  track: SweepTrack
}

export function StreamSweepTracks({ rows }: { rows: SweepRow[] }) {
  const { t } = useTranslation('common')
  if (rows.length === 0) return <p className="text-muted">{t('repair.stream_sweep.none')}</p>
  return (
    <div className="max-h-64 overflow-auto">
      <table className="w-full text-left">
        <thead className="text-muted">
          <tr>
            <th className="pr-3 font-medium">{t('repair.stream_sweep.col_video')}</th>
            <th className="pr-3 font-medium">{t('repair.stream_sweep.col_track')}</th>
            <th className="pr-3 font-medium">{t('repair.stream_sweep.col_language')}</th>
            <th className="pr-3 font-medium">{t('repair.stream_sweep.col_action')}</th>
            <th className="font-medium">{t('repair.stream_sweep.col_reason')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.slice(0, ROWS_SHOWN).map(({ video, track }, i, shown) => (
            <tr key={`${video}:${track.sub_index}`} className="align-top">
              <td className="pr-3 break-all text-foreground">
                {i > 0 && shown[i - 1].video === video ? '' : video.split('/').pop()}
              </td>
              <td className="pr-3">
                #{track.sub_index} {track.codec}
                {track.kind !== 'full' ? ` (${track.kind})` : ''}
              </td>
              <td className="pr-3">{track.language}</td>
              <td className="pr-3">{t(`repair.stream_sweep.action.${track.action}`)}</td>
              <td className="text-muted">{reasonLabel(t, track.reason)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
