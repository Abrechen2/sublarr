/**
 * Top of Settings > General: what is missing or broken, and what is worth switching on.
 *
 * A hint only links to the page that configures it. Settings that change files keep
 * their risk confirmation there; this list repeats its warning and never switches.
 */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { AlertTriangle, ArrowRight, Lightbulb } from 'lucide-react'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { useSetupHints } from '@/hooks/useSetupHints'
import type { SetupHint } from '@/api/system/setupHints'

/** Hint ids that carry a name (one per failing job) share one text. */
const textKey = (id: string) => (id.startsWith('job_failed_') ? 'job_failed' : id)

const LABEL = {
  required: { key: 'setup_hints.required', text: 'text-warning', border: 'border-warning' },
  problem: { key: 'setup_hints.problem', text: 'text-error', border: 'border-error' },
  recommended: { key: 'setup_hints.recommended', text: 'text-info', border: 'border-border' },
} as const

const BUTTON =
  'inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-1.5 text-sm hover:bg-surface-hover'

function RiskWarning({ riskKeys }: { riskKeys: string[] }) {
  const { t: tc } = useTranslation('common')
  if (riskKeys.length === 0) return null
  return (
    <div className="mt-2 rounded-md border border-error bg-error-bg px-3 py-2 text-xs">
      <p className="flex items-center gap-1.5 font-semibold text-error">
        <AlertTriangle size={13} />
        {tc('danger.warning')}
      </p>
      {riskKeys.map((key) => (
        <p key={key} className="mt-1">
          {tc(`danger.settings.${key}.what`)}
        </p>
      ))}
      <p className="mt-1">{tc('danger.retention')}</p>
    </div>
  )
}

interface CardProps {
  hint: SetupHint
  onHide: () => void
}

function HintCard({ hint, onHide }: CardProps) {
  const { t } = useTranslation('settings')
  const label = LABEL[hint.severity]
  return (
    <li
      data-testid={`setup-hint-${hint.id}`}
      className={`rounded-lg border bg-surface p-3 ${label.border}`}
    >
      <p className={`text-xs font-semibold ${label.text}`}>{t(label.key)}</p>
      <p className="mt-0.5 text-sm font-medium">
        {t(`setup_hints.items.${textKey(hint.id)}.title`, hint.params)}
      </p>
      <p className="mt-0.5 text-sm text-muted">
        {t(`setup_hints.items.${textKey(hint.id)}.body`, hint.params)}
      </p>
      <RiskWarning riskKeys={hint.risk_keys} />
      <div className="mt-2 flex flex-wrap gap-2">
        <Link
          to={hint.path}
          data-testid={`setup-hint-action-${hint.id}`}
          className={BUTTON}
          onClick={() => {
            if (hint.field) sessionStorage.setItem('highlight-setting', hint.field)
          }}
        >
          {t('setup_hints.configure')}
          <ArrowRight size={14} />
        </Link>
        {hint.severity === 'recommended' && (
          <button
            type="button"
            data-testid={`setup-hint-hide-${hint.id}`}
            className="px-2 py-1.5 text-sm text-muted hover:underline"
            onClick={onHide}
          >
            {t('setup_hints.hide')}
          </button>
        )}
      </div>
    </li>
  )
}

export function SetupHintsSection() {
  const { t } = useTranslation('settings')
  const { hints, isLoading, isError, setDismissed } = useSetupHints()
  const [showHidden, setShowHidden] = useState(false)
  const open = hints.filter((h) => !h.dismissed)
  const hidden = hints.filter((h) => h.dismissed)

  return (
    <SettingsSection
      title={t('setup_hints.title')}
      description={t('setup_hints.description')}
      icon={<Lightbulb size={16} className="text-info" />}
    >
      {isError && <p className="text-sm text-error">{t('setup_hints.load_failed')}</p>}
      {!isError && !isLoading && open.length === 0 && (
        <p className="text-sm text-muted">{t('setup_hints.all_done')}</p>
      )}
      <ul className="space-y-2">
        {open.map((hint) => (
          <HintCard
            key={hint.id}
            hint={hint}
            onHide={() => setDismissed({ id: hint.id, dismissed: true })}
          />
        ))}
      </ul>
      {hidden.length > 0 && (
        <div className="mt-3">
          <button
            type="button"
            data-testid="setup-hints-show-hidden"
            aria-expanded={showHidden}
            className="text-sm text-muted hover:underline"
            onClick={() => setShowHidden((v) => !v)}
          >
            {t('setup_hints.hidden', { count: hidden.length })}
          </button>
          {showHidden && (
            <ul className="mt-2 space-y-1">
              {hidden.map((hint) => (
                <li key={hint.id} className="flex flex-wrap items-center gap-2 text-sm">
                  <span>{t(`setup_hints.items.${textKey(hint.id)}.title`, hint.params)}</span>
                  <button
                    type="button"
                    data-testid={`setup-hint-restore-${hint.id}`}
                    className={BUTTON}
                    onClick={() => setDismissed({ id: hint.id, dismissed: false })}
                  >
                    {t('setup_hints.restore')}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </SettingsSection>
  )
}
