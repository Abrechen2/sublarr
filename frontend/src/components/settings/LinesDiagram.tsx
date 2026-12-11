import { useTranslation } from 'react-i18next'
import { ArrowRight } from 'lucide-react'

/** One subtitle line. `text` is a key under settings:explainers.lines. */
export interface DiagramLine {
  readonly text: string
  readonly time?: string
  readonly state?: 'new' | 'removed'
}

function Column({ title, lines }: { readonly title: string; readonly lines: readonly DiagramLine[] }) {
  const { t } = useTranslation('settings')
  return (
    <div className="flex-1 min-w-[170px] flex flex-col gap-1.5">
      <span className="text-[10px] font-bold uppercase tracking-wider text-[var(--text-muted)]">{title}</span>
      <div className="rounded-md border border-[var(--border)] bg-[var(--bg-elevated)] p-2 flex flex-col gap-1">
        {lines.map((l) => (
          <div
            key={`${l.time ?? ''}${l.text}`}
            data-state={l.state ?? 'keep'}
            className="flex gap-2 text-[11px] leading-snug"
            style={{
              color: l.state === 'removed' ? 'var(--text-muted)' : l.state === 'new' ? 'var(--success)' : 'var(--text-primary)',
              textDecoration: l.state === 'removed' ? 'line-through' : undefined,
            }}
          >
            {l.time && <span className="font-mono text-[var(--text-muted)] shrink-0">{l.time}</span>}
            <span>{t(`explainers.lines.${l.text}`)}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

/** Before/after picture of a few subtitle lines. */
export function LinesDiagram({
  before,
  after,
}: {
  readonly before: readonly DiagramLine[]
  readonly after: readonly DiagramLine[]
}) {
  const { t } = useTranslation('settings')
  return (
    <div className="flex items-stretch gap-2" data-testid="lines-diagram">
      <Column title={t('explainers.before', 'Before')} lines={before} />
      <div className="flex items-center text-[var(--accent)]" aria-hidden="true">
        <ArrowRight size={18} />
      </div>
      <Column title={t('explainers.after', 'After')} lines={after} />
    </div>
  )
}
