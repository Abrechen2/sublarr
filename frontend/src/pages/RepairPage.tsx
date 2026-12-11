import { Link } from 'react-router-dom'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { PageHeader } from '@/components/layout/PageHeader'
import { SubtitleRepairPanel } from '@/components/repair/SubtitleRepairPanel'

export function RepairPage() {
  const { t } = useTranslation('common')
  return (
    <div data-testid="repair-page" className="mx-auto w-full max-w-form space-y-4">
      <PageHeader title={t('repair_page.page_title')} subtitle={t('repair_page.page_subtitle')} />
      <div className="rounded-lg border border-[var(--border)] bg-[var(--bg-surface)] p-4 space-y-1">
        <h2 className="m-0 text-sm font-semibold text-foreground">{t('repair_page.scope_title')}</h2>
        <p className="m-0 text-xs leading-relaxed text-muted">{t('repair_page.scope_text')}</p>
        <p
          data-testid="repair-warning"
          className="m-0 mt-2 flex items-start gap-1.5 text-xs leading-relaxed"
          style={{ color: 'var(--warning)' }}
        >
          <TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          {t('repair_page.warning')}
        </p>
        <Link
          to="/settings/automation/subtitle"
          className="inline-block text-xs text-[var(--accent)] underline pt-1"
        >
          {t('repair_page.scope_link')}
        </Link>
      </div>
      <SubtitleRepairPanel />
    </div>
  )
}
