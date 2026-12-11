import { useTranslation } from 'react-i18next'

export interface SummaryItem {
  /** Id of the wizard step that sets this. */
  step: string
  label: string
  value: string
}

interface Props {
  items: SummaryItem[]
  next: string[]
  onEdit: (step: string) => void
}

/** What the wizard configured and what happens after it. */
export function SetupSummary({ items, next, onEdit }: Props) {
  const { t } = useTranslation('onboarding')
  return (
    <div className="space-y-4 text-left">
      <dl className="space-y-2">
        {items.map((item) => (
          <div key={item.step} data-testid={`summary-${item.step}`} className="flex items-start gap-3 text-sm">
            <dt className="w-32 shrink-0" style={{ color: 'var(--text-muted)' }}>{item.label}</dt>
            <dd className="flex-1 min-w-0 break-words" style={{ color: 'var(--text-primary)' }}>{item.value}</dd>
            <button
              type="button"
              data-testid={`summary-edit-${item.step}`}
              onClick={() => onEdit(item.step)}
              className="text-xs underline shrink-0"
              style={{ color: 'var(--accent)' }}
            >
              {t('summary.edit')}
            </button>
          </div>
        ))}
      </dl>
      <div className="space-y-1">
        <div className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
          {t('summary.next_title')}
        </div>
        <ul className="list-disc pl-5 text-xs space-y-1" style={{ color: 'var(--text-secondary)' }}>
          {next.map((line) => <li key={line} data-testid="next-step">{line}</li>)}
        </ul>
      </div>
    </div>
  )
}
