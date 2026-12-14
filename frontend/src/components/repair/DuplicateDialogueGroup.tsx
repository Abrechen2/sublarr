/**
 * One group of episodes whose subtitles hold the same dialogue: every member
 * with its episode label, what the download history says about it, and — where
 * the video has an embedded track — whether the file fits its own video.
 */
import { useTranslation } from 'react-i18next'
import type { DuplicateDialogueGroup as Group } from '@/api/system/repair'

interface Props {
  group: Group
  picked: Set<string>
  onToggle: (path: string) => void
}

export function DuplicateDialogueGroup({ group, picked, onToggle }: Props) {
  const { t } = useTranslation('common')
  const near = group.match === 'near'
  return (
    <li className="rounded-md border border-border p-2 space-y-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-foreground font-medium">{group.series}</span>
        <span className="text-muted">
          {group.language} · {group.format} · {group.dialogue_lines}
        </span>
        {near && (
          <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-accent-bg text-accent">
            {t('repair.duplicate_dialogue.near', {
              percent: Math.round((group.similarity ?? 0) * 100),
            })}
          </span>
        )}
        {group.duplicate_video && (
          <span
            data-testid="dup-video-badge"
            className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-accent-bg text-accent"
          >
            {t('repair.duplicate_dialogue.duplicate_video')}
          </span>
        )}
        {group.undecided && !group.duplicate_video && (
          <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-warning-bg text-warning">
            {t('repair.duplicate_dialogue.undecided')}
          </span>
        )}
      </div>
      {group.duplicate_video && (
        <p className="m-0 text-[11px] text-muted" data-testid="dup-video-note">
          {t('repair.duplicate_dialogue.duplicate_video_note')}
        </p>
      )}
      <ul className="space-y-1">
        {group.members.map((m) => {
          const name = m.sidecar.split('/').pop() ?? m.sidecar
          return (
            <li key={m.sidecar} className="flex items-start gap-2 break-all">
              {!group.duplicate_video && (
                <input
                  type="checkbox"
                  aria-label={name}
                  checked={picked.has(m.sidecar)}
                  onChange={() => onToggle(m.sidecar)}
                  className="mt-0.5"
                />
              )}
              {m.episode && (
                <span className="shrink-0 rounded bg-surface-hover px-1.5 py-0.5 font-mono text-[10px] text-foreground">
                  {m.episode}
                </span>
              )}
              <span>
                <span className="text-foreground">{name}</span>
                <span className="text-muted">
                  {' '}
                  — {t(`repair.duplicate_dialogue.provenance_${m.provenance}`)}
                  {m.release ? `: ${m.release}` : ''}
                </span>
                {m.likely_owner && (
                  <span className="ml-2 rounded px-1.5 py-0.5 text-[10px] font-medium bg-success-bg text-success">
                    {t('repair.duplicate_dialogue.likely_owner')}
                  </span>
                )}
                {!m.likely_owner && m.flagged && (m.embedded_lift != null || (m.evidence?.length ?? 0) > 0) && (
                  <span className="ml-2 rounded px-1.5 py-0.5 text-[10px] font-medium bg-warning-bg text-warning">
                    {t('repair.duplicate_dialogue.likely_stranger')}
                  </span>
                )}
                {(m.evidence ?? []).length > 0 && (
                  <span className="block text-[11px] text-muted" data-testid="dup-evidence">
                    {(m.evidence ?? [])
                      .map(
                        (e) =>
                          `${t(`repair.duplicate_dialogue.evidence_${e.kind}`)}: ${t(`repair.duplicate_dialogue.evidence_${e.verdict}`)}`,
                      )
                      .join(' · ')}
                  </span>
                )}
              </span>
            </li>
          )
        })}
      </ul>
    </li>
  )
}
