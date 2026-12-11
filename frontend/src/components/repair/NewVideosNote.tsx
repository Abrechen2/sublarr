import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { TriangleAlert, ShieldCheck } from 'lucide-react'
import { ExplainerButton } from '@/components/settings/ExplainerButton'
import type { ExplainerTopic } from '@/components/settings/explainers'

type NewVideos = 'manual' | 'automation' | 'in_card'
/** risky = rewrites the video file; safe = only moves or edits subtitle files, restorable. */
type Risk = 'risky' | 'safe'

/**
 * Footer of a repair tool: what the tool does as a picture, and whether new
 * videos get the same treatment on their own (and where to switch it on).
 */
export function NewVideosNote({
  topic,
  newVideos,
  risk,
}: {
  readonly topic: ExplainerTopic
  readonly newVideos: NewVideos
  readonly risk: Risk
}) {
  const { t } = useTranslation('common')
  return (
    <div
      data-testid={`new-videos-note-${topic}`}
      className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted -mt-1 pb-1"
    >
      <span
        data-testid={`risk-${risk}-${topic}`}
        className="inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded"
        style={{
          color: risk === 'risky' ? 'var(--warning)' : 'var(--success)',
          backgroundColor: `color-mix(in srgb, ${risk === 'risky' ? 'var(--warning)' : 'var(--success)'} 14%, transparent)`,
        }}
      >
        {risk === 'risky' ? <TriangleAlert size={11} aria-hidden="true" /> : <ShieldCheck size={11} aria-hidden="true" />}
        {t(`repair_page.risk_${risk}`)}
      </span>
      <span>{t(`repair_page.risk_${risk}_text`)}</span>
      <ExplainerButton topic={topic} />
      {newVideos === 'manual' && <span>{t('repair_page.new_manual')}</span>}
      {newVideos === 'in_card' && <span>{t('repair_page.new_sign')}</span>}
      {newVideos === 'automation' && (
        <span>
          {t('repair_page.new_auto')}{' '}
          <Link to="/settings/automation/subtitle" className="text-[var(--accent)] underline">
            {t('repair_page.new_auto_link')}
          </Link>
        </span>
      )}
    </div>
  )
}
