/**
 * One group of episodes whose subtitles hold the same dialogue. Each member shows
 * its episode, a checkbox (never for a locked group) and whether it is the
 * suggestion; file names and the witnesses' verdicts open on demand.
 */
import { useTranslation } from 'react-i18next'
import type { DuplicateDialogueGroup as Group } from '@/api/system/repair'

export type GroupKind = 'suggested' | 'manual' | 'locked'

/** Locked first (nothing may move), then undecided (the user decides), the rest is suggested. */
export function groupKind(group: Group): GroupKind {
  if (group.ambiguous || group.duplicate_video) return 'locked'
  return group.undecided ? 'manual' : 'suggested'
}

interface Props {
  group: Group
  picked: Set<string>
  onToggle: (path: string) => void
}

export function DuplicateDialogueGroup({ group, picked, onToggle }: Props) {
  const { t } = useTranslation('common')
  const near = group.match === 'near'
  const kind = groupKind(group)
  return (
    <li className="rounded-md border border-border p-2 space-y-1.5" data-testid={`dup-group-${kind}`}>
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
        {group.ambiguous && !group.duplicate_video && (
          <span
            data-testid="dup-ambiguous-badge"
            className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-accent-bg text-accent"
          >
            {t('repair.duplicate_dialogue.ambiguous')}
          </span>
        )}
        {kind === 'manual' && (
          <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-warning-bg text-warning">
            {t('repair.duplicate_dialogue.undecided')}
          </span>
        )}
      </div>
      {kind === 'locked' && (
        <p className="m-0 text-[11px] text-muted" data-testid="dup-lock-reason">
          {group.duplicate_video
            ? t('repair.duplicate_dialogue.duplicate_video_note')
            : t('repair.duplicate_dialogue.ambiguous_note')}
        </p>
      )}
      <ul className="space-y-1">
        {group.members.map((m) => {
          const name = m.sidecar.split('/').pop() ?? m.sidecar
          return (
            <li key={m.sidecar} className="flex flex-wrap items-center gap-2">
              {kind !== 'locked' && (
                <input
                  type="checkbox"
                  aria-label={name}
                  checked={picked.has(m.sidecar)}
                  onChange={() => onToggle(m.sidecar)}
                />
              )}
              {m.episode && (
                <span className="shrink-0 rounded bg-surface-hover px-1.5 py-0.5 font-mono text-[10px] text-foreground">
                  {m.episode}
                </span>
              )}
              {kind === 'suggested' && m.flagged && (
                <span
                  data-testid="dup-suggestion"
                  className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-warning-bg text-warning"
                >
                  {t('repair.duplicate_dialogue.suggestion')}
                </span>
              )}
              {m.likely_owner && (
                <span className="rounded px-1.5 py-0.5 text-[10px] font-medium bg-success-bg text-success">
                  {t('repair.duplicate_dialogue.likely_owner')}
                </span>
              )}
            </li>
          )
        })}
      </ul>
      <details className="text-[11px] text-muted" data-testid="dup-details">
        <summary className="cursor-pointer select-none">{t('repair.duplicate_dialogue.details')}</summary>
        <ul className="mt-1 space-y-1.5">
          {group.members.map((m) => (
            <li key={m.sidecar} className="break-all">
              <span className="text-foreground">{m.sidecar.split('/').pop() ?? m.sidecar}</span>
              <span>
                {' '}
                — {t(`repair.duplicate_dialogue.provenance_${m.provenance}`)}
                {m.release ? `: ${m.release}` : ''}
              </span>
              {(m.evidence ?? []).length > 0 && (
                <span className="block" data-testid="dup-evidence">
                  {(m.evidence ?? [])
                    .map(
                      (e) =>
                        `${t(`repair.duplicate_dialogue.evidence_${e.kind}`)}: ${t(`repair.duplicate_dialogue.evidence_${e.verdict}`)}${e.kind === 'owner_elsewhere' ? ` (${e.detail})` : ''}`,
                    )
                    .join(' · ')}
                </span>
              )}
            </li>
          ))}
        </ul>
      </details>
    </li>
  )
}
