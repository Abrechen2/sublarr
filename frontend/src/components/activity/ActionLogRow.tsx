/**
 * One entry of the action log: icon, "Title · episode: what happened", a fact
 * line, the trigger pill and the undo slot. A click on the text expands the
 * technical details. The undo button opens a confirmation whose text depends
 * on undo.kind; it stays disabled until an onUndo handler is wired (undo
 * endpoint, docs/ACTION_LOG.md).
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { ActionLogEntry } from '@/api/system/activity'
import {
  GROUP_ICONS, factLine, fileName, headline, isAutomatic, languageName, relativeTime, shortDate,
} from './actionLogFormat'

export type UndoHandler = (entry: ActionLogEntry) => void

function TriggerPill({ entry }: { entry: ActionLogEntry }) {
  const { t } = useTranslation('activity')
  if (!entry.trigger) return null
  const automatic = isAutomatic(entry.trigger)
  return (
    <span
      data-testid="trigger-pill"
      className={`shrink-0 rounded-full border px-2 py-px text-[11.5px] ${
        automatic ? 'border-accent-dim text-accent' : 'border-border text-muted'
      }`}
    >
      {t(`history.log.triggers.${entry.trigger}`)}
    </span>
  )
}

function UndoSlot({ entry, onOpen, canUndo }: {
  entry: ActionLogEntry; onOpen: () => void; canUndo: boolean
}) {
  const { t, i18n } = useTranslation('activity')
  const undo = entry.undo
  const muted = 'shrink-0 whitespace-nowrap text-xs text-muted'
  if (!undo) return <span className={muted}>{t('history.log.undo.nothing')}</span>
  if (undo.undone_at) {
    return (
      <span className="shrink-0 rounded-full border border-success px-2 py-px text-[11.5px] text-success">
        {t('history.log.undo.done')}
      </span>
    )
  }
  const date = undo.expires_at ? shortDate(undo.expires_at, i18n.language) : null
  if (undo.expired) {
    return <span className={muted}>{t('history.log.undo.expired', { date: date ?? '' })}</span>
  }
  const label = !date
    ? t('history.log.undo.button_no_date')
    : undo.kind === 'trash_batch'
      ? t('history.log.undo.button_trash', { date })
      : t('history.log.undo.button', { date })
  return (
    <button
      type="button"
      data-testid="undo-button"
      disabled={!canUndo}
      onClick={onOpen}
      className="shrink-0 whitespace-nowrap rounded-md border border-accent px-2.5 py-1 text-[12.5px] text-accent hover:bg-accent-subtle disabled:cursor-not-allowed disabled:opacity-50"
    >
      {label}
    </button>
  )
}

function UndoConfirm({ entry, onUndo, onClose }: {
  entry: ActionLogEntry; onUndo: UndoHandler; onClose: () => void
}) {
  const { t } = useTranslation('activity')
  const kind = entry.undo?.kind ?? 'db'
  const file = fileName(entry.file_path)
  return (
    <div
      data-testid={`undo-confirm-${entry.id}`}
      className="mt-2.5 rounded-md border border-warning bg-warning-bg px-3 py-2.5 text-[13px]"
    >
      <b className="text-warning">{t(`history.log.undo.confirm.${kind}.title`)}</b>{' '}
      {t(`history.log.undo.confirm.${kind}.body`, { file })}
      <div className="mt-2.5 flex gap-2">
        <button
          type="button"
          onClick={() => { onUndo(entry); onClose() }}
          className="rounded-md bg-accent px-3 py-1.5 font-semibold text-white"
        >
          {t(`history.log.undo.confirm.${kind}.go`)}
        </button>
        <button
          type="button"
          onClick={onClose}
          className="rounded-md border border-border bg-surface px-3 py-1.5 text-foreground"
        >
          {t('history.log.undo.cancel')}
        </button>
      </div>
    </div>
  )
}

function Details({ entry }: { entry: ActionLogEntry }) {
  const { t } = useTranslation('activity')
  const rows: [string, string][] = []
  if (entry.file_path) rows.push([t('history.log.expand.file'), entry.file_path])
  if (entry.job_id) rows.push([t('history.log.expand.job'), entry.job_id])
  rows.push([t('history.log.expand.status'), entry.status])
  for (const [key, value] of Object.entries({ ...(entry.params ?? {}), ...(entry.details ?? {}) })) {
    rows.push([key, typeof value === 'string' ? value : JSON.stringify(value)])
  }
  return (
    <dl
      data-testid={`action-details-${entry.id}`}
      className="mt-2 grid grid-cols-[max-content_1fr] gap-x-3 gap-y-0.5 rounded-md bg-deep px-2.5 py-2 text-[12.5px] text-muted"
    >
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt>{k}</dt>
          <dd className="break-all font-mono text-secondary">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

export function ActionLogRow({ entry, onUndo }: { entry: ActionLogEntry; onUndo?: UndoHandler }) {
  const { t, i18n } = useTranslation('activity')
  const [expanded, setExpanded] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const Icon = GROUP_ICONS[entry.group] ?? GROUP_ICONS.other
  const sub = [
    factLine(entry, t),
    languageName(entry.language, i18n.language),
    relativeTime(entry.created_at, i18n.language),
  ].filter(Boolean).join(' · ')
  const failed = entry.status === 'failed' || entry.status === 'warning'

  return (
    <div
      data-testid={`action-row-${entry.id}`}
      className={`mb-2.5 rounded-lg border border-border bg-surface px-3.5 py-3 ${
        entry.undo?.expired ? 'opacity-70' : ''
      }`}
    >
      <div className="flex items-center gap-3">
        <div className="grid h-8 w-8 flex-none place-items-center rounded-md bg-elevated text-secondary">
          <Icon size={16} aria-hidden />
        </div>
        <button
          type="button"
          data-testid={`action-summary-${entry.id}`}
          aria-expanded={expanded}
          onClick={() => setExpanded((e) => !e)}
          className="min-w-0 flex-1 text-left"
          title={entry.file_path ?? undefined}
        >
          <div className="truncate font-semibold text-foreground">{headline(entry, t)}</div>
          <div className="truncate text-[12.5px] text-muted">{sub}</div>
        </button>
        {failed && (
          <span className="shrink-0 rounded-full border border-error px-2 py-px text-[11.5px] text-error">
            {t(`history.log.status.${entry.status}`)}
          </span>
        )}
        <TriggerPill entry={entry} />
        <UndoSlot entry={entry} canUndo={!!onUndo} onOpen={() => setConfirming((c) => !c)} />
      </div>
      {expanded && <Details entry={entry} />}
      {confirming && onUndo && (
        <UndoConfirm entry={entry} onUndo={onUndo} onClose={() => setConfirming(false)} />
      )}
    </div>
  )
}
