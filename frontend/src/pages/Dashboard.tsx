import { useTranslation } from 'react-i18next'
import { PageHeader } from '@/components/layout/PageHeader'
import { StatusStripe } from '@/components/dashboard/StatusStripe'
import { MetricsRow } from '@/components/dashboard/MetricsRow'
import { ActivityFeed } from '@/components/dashboard/ActivityFeed'
import { DashboardSidebar } from '@/components/dashboard/DashboardSidebar'
import { BudgetWidget } from '@/components/dashboard/BudgetWidget'

/**
 * From lg up the dashboard fits one screen: the feed (with the compact budget under it) on the
 * left, the status panels in two columns on the right; lists scroll inside their cards, never the
 * page. Below lg everything stacks and the page scrolls as usual.
 */
export function Dashboard() {
  const { t } = useTranslation('dashboard')

  return (
    <div className="space-y-3 lg:flex lg:flex-col lg:h-[calc(100vh-5.5rem)] lg:min-h-[560px] lg:space-y-0 lg:gap-3">
      <PageHeader title={t('title')} className="lg:mb-0" />
      <StatusStripe />
      <MetricsRow />
      <div className="flex flex-col lg:flex-row gap-3 lg:flex-1 lg:min-h-0">
        <div className="flex flex-col gap-3 lg:flex-1 lg:min-w-0 lg:min-h-0">
          <ActivityFeed />
          <BudgetWidget compact />
        </div>
        <DashboardSidebar />
      </div>
    </div>
  )
}
