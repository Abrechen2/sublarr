import { useCallback, useMemo } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { PageHeader } from '@/components/layout/PageHeader'
import { PillTabs } from '@/components/shared/PillTabs'
import { NowTab } from '@/components/activity/NowTab'
import { ScheduledTab } from '@/components/activity/ScheduledTab'
import { UnifiedHistoryTab } from '@/components/activity/UnifiedHistoryTab'
import { BlacklistPage } from '@/pages/Blacklist'
import { useRunningTasks } from '@/hooks/useRunningTasks'

// ─── Types ────────────────────────────────────────────────────────────────────

const VALID_TABS = ['now', 'scheduled', 'history', 'blacklist'] as const
type TabId = typeof VALID_TABS[number]

const DEFAULT_TAB: TabId = 'now'

// The former Queue and Translations tabs live on in "Now"; old links and
// bookmarks (?tab=queue, ?tab=translations) keep landing there.
const LEGACY_TABS: Record<string, TabId> = { queue: 'now', translations: 'now' }

function isValidTab(value: string | null): value is TabId {
  return value !== null && (VALID_TABS as readonly string[]).includes(value)
}

function resolveTab(value: string | null): TabId {
  if (isValidTab(value)) return value
  return (value && LEGACY_TABS[value]) || DEFAULT_TAB
}

// ─── ActivityPage ─────────────────────────────────────────────────────────────

export function ActivityPage() {
  const { t } = useTranslation('activity')
  const [searchParams, setSearchParams] = useSearchParams()

  const rawTab = searchParams.get('tab')
  const activeTab: TabId = resolveTab(rawTab)

  const handleTabChange = useCallback(
    (tabId: string) => {
      if (isValidTab(tabId)) {
        setSearchParams({ tab: tabId }, { replace: true })
      }
    },
    [setSearchParams],
  )

  const { data: running, isError } = useRunningTasks()
  const runningCount = isError || running?.partial ? undefined : running?.tasks.length || undefined

  const tabs = useMemo(
    () => [
      { id: 'now' as const, label: t('tabs.now', 'Now'), count: runningCount },
      { id: 'scheduled' as const, label: t('tabs.scheduled', 'Scheduled') },
      { id: 'history' as const, label: t('tabs.history', 'History') },
      { id: 'blacklist' as const, label: t('tabs.blacklist', 'Blacklist') },
    ],
    [t, runningCount],
  )

  return (
    <div data-testid="activity-page" className="space-y-5">
      <PageHeader
        title={t('page_title', 'Activity')}
        subtitle={t('page_subtitle', 'Monitor subtitle searches, downloads, and translation jobs')}
      />

      <PillTabs tabs={tabs} activeTab={activeTab} onChange={handleTabChange} />

      <div data-testid={`tab-content-${activeTab}`}>
        {activeTab === 'now' && <NowTab />}
        {activeTab === 'scheduled' && <ScheduledTab />}
        {activeTab === 'history' && <UnifiedHistoryTab />}
        {activeTab === 'blacklist' && <BlacklistPage />}
      </div>
    </div>
  )
}
