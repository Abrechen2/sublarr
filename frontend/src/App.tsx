import { lazy, Suspense, useState, useEffect, useCallback } from 'react'
import { basePath } from '@/basePath'
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { IconSidebar } from '@/components/layout/IconSidebar'
import { UpdateBanner } from '@/components/layout/UpdateBanner'
import { RestorePausedBanner } from '@/components/layout/RestorePausedBanner'
import { DatabaseGuardBanner } from '@/components/layout/DatabaseGuardBanner'
import { WhatsNewModal } from '@/components/layout/WhatsNewModal'
import { useWhatsNew } from '@/hooks/useWhatsNew'
import { UsageStatsConsentGate } from '@/components/usage-stats/UsageStatsConsentGate'
import { BottomNav } from '@/components/layout/BottomNav'
import { StatusBar } from '@/components/layout/StatusBar'
import { ToastContainer, toast } from '@/components/shared/Toast'
import {
  PageSkeleton,
  LibrarySkeleton,
  FormSkeleton,
} from '@/components/shared/PageSkeleton'
import { useWebSocket } from '@/hooks/useWebSocket'
import { WebSocketProvider } from '@/contexts/WebSocketContext'
import { GlobalSearchModal } from '@/components/search/GlobalSearchModal'
import { QuickActionsFAB } from '@/components/quick-actions/QuickActionsFAB'
import { KeyboardShortcutsModal } from '@/components/quick-actions/KeyboardShortcutsModal'
import { useKeyboardShortcuts } from '@/hooks/useKeyboardShortcuts'
import { AuthGuard } from '@/components/auth/AuthGuard'
import { ErrorBoundary } from '@/components/shared/ErrorBoundary'
import FirstRunWizard, { shouldShowWizard } from '@/components/Setup/FirstRunWizard'
import { useOnboardingStatus, useSetupStatus } from '@/hooks/useSystemApi'
import { clearOnboardingPending, isFirstRun, markOnboardingPending, shouldOpenOnboarding } from '@/components/Setup/onboardingRedirect'
import { useConfig } from '@/hooks/useApi'

// Route-level code splitting: each page is lazy-loaded as a separate chunk
const Dashboard = lazy(() => import('@/pages/Dashboard').then(m => ({ default: m.Dashboard })))
const ActivityPage = lazy(() => import('@/pages/ActivityPage').then(m => ({ default: m.ActivityPage })))
const SettingsPage = lazy(() => import('@/pages/Settings').then(m => ({ default: m.SettingsPage })))
const LibraryPage = lazy(() => import('@/pages/Library').then(m => ({ default: m.LibraryPage })))
const SeriesDetailPage = lazy(() => import('@/pages/SeriesDetail').then(m => ({ default: m.SeriesDetailPage })))
const NotFoundPage = lazy(() => import('@/pages/NotFound').then(m => ({ default: m.NotFoundPage })))
const Onboarding = lazy(() => import('@/pages/Onboarding'))
const SetupPage = lazy(() => import('@/pages/Setup').then(m => ({ default: m.SetupPage })))
const LoginPage = lazy(() => import('@/pages/Login').then(m => ({ default: m.LoginPage })))
const MovieDetailPage = lazy(() => import('@/pages/MovieDetail').then(m => ({ default: m.MovieDetailPage })))
const StatisticsPage = lazy(() => import('@/pages/StatisticsPage').then(m => ({ default: m.StatisticsPage })))
const StudioPage = lazy(() => import('@/pages/Studio'))
const RepairPage = lazy(() => import('@/pages/RepairPage').then(m => ({ default: m.RepairPage })))
const HealthPage = lazy(() => import('@/pages/HealthPage').then(m => ({ default: m.HealthPage })))
const ProvidersOverviewPage = lazy(() => import('@/pages/ProvidersOverview').then(m => ({ default: m.ProvidersOverviewPage })))
const WantedPage = lazy(() => import('@/pages/Wanted').then(m => ({ default: m.WantedPage })))
const TrashPage = lazy(() => import('@/pages/Trash').then(m => ({ default: m.TrashPage })))
const LogsPage = lazy(() => import('@/pages/Logs').then(m => ({ default: m.LogsPage })))

export function seedSession(status: import('@/lib/types').AuthStatus) {
  queryClient.setQueryData(['auth-status'], status)
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 60_000,
      // Mutations invalidate their queries explicitly and config changes now
      // invalidate via the config_updated WS event (see GlobalWebSocketListener) —
      // focus refetch only re-fired whole pages (5+ GETs) on every alt-tab, which
      // low-power hosts feel.
      refetchOnWindowFocus: false,
    },
  },
})

function AnimatedRoutes() {
  const location = useLocation()
  const isAuthRoute = location.pathname === '/setup' || location.pathname === '/login'

  if (isAuthRoute) {
    return (
      <Routes location={location}>
        <Route path="/setup" element={<Suspense fallback={<PageSkeleton />}><SetupPage /></Suspense>} />
        <Route path="/login" element={<Suspense fallback={<PageSkeleton />}><LoginPage /></Suspense>} />
      </Routes>
    )
  }

  return (
    <AuthGuard>
      <div key={location.pathname} className="page-enter">
        <Routes location={location}>
          <Route path="/" element={<Suspense fallback={<PageSkeleton />}><Dashboard /></Suspense>} />
          <Route path="/library" element={<ErrorBoundary><Suspense fallback={<LibrarySkeleton />}><LibraryPage /></Suspense></ErrorBoundary>} />
          <Route path="/library/series/:id" element={<Suspense fallback={<PageSkeleton />}><SeriesDetailPage /></Suspense>} />
          <Route path="/activity" element={<Suspense fallback={<PageSkeleton />}><ActivityPage /></Suspense>} />
          <Route path="/wanted" element={<Suspense fallback={<PageSkeleton />}><WantedPage /></Suspense>} />
          <Route path="/trash" element={<Suspense fallback={<PageSkeleton />}><TrashPage /></Suspense>} />
          {/* Redirect old routes to unified Activity page tabs */}
          <Route path="/queue" element={<Navigate to="/activity?tab=now" replace />} />
          <Route path="/history" element={<Navigate to="/activity?tab=history" replace />} />
          <Route path="/blacklist" element={<Navigate to="/activity?tab=blacklist" replace />} />
          <Route path="/settings/*" element={<ErrorBoundary><Suspense fallback={<FormSkeleton />}><SettingsPage /></Suspense></ErrorBoundary>} />
          <Route path="/language-profiles" element={<Navigate to="/settings/subtitles/languages" replace />} />
          <Route path="/movies/:id" element={<Suspense fallback={<FormSkeleton />}><MovieDetailPage /></Suspense>} />
          <Route path="/statistics" element={<Suspense fallback={<PageSkeleton />}><StatisticsPage /></Suspense>} />
          <Route path="/studio" element={<Suspense fallback={<PageSkeleton />}><StudioPage /></Suspense>} />
          <Route path="/repair/*" element={<Suspense fallback={<PageSkeleton />}><RepairPage /></Suspense>} />
          <Route path="/health" element={<Suspense fallback={<PageSkeleton />}><HealthPage /></Suspense>} />
          <Route path="/providers" element={<Suspense fallback={<PageSkeleton />}><ProvidersOverviewPage /></Suspense>} />
          {/* Redirect old standalone pages into settings sub-routes */}
          <Route path="/tasks" element={<Navigate to="/settings/automation" replace />} />
          <Route path="/plugins" element={<Navigate to="/settings/providers" replace />} />
          <Route path="/logs" element={<Suspense fallback={<PageSkeleton />}><LogsPage /></Suspense>} />
          <Route path="/onboarding" element={<Suspense fallback={<PageSkeleton />}><Onboarding /></Suspense>} />
          <Route path="*" element={<Suspense fallback={<PageSkeleton />}><NotFoundPage /></Suspense>} />
        </Routes>
      </div>
    </AuthGuard>
  )
}

function GlobalWebSocketListener() {
  const { t } = useTranslation('common')

  useWebSocket({
    onWebhookReceived: (data: unknown) => {
      const d = data as Record<string, unknown>
      toast(t('global_toasts.webhook_received', { title: String(d.title ?? t('global_toasts.download_received')) }), 'info')
    },
    onWebhookCompleted: (data: unknown) => {
      const d = data as Record<string, unknown>
      toast(t('global_toasts.auto_processed', { title: String(d.title ?? d.file_path ?? t('global_toasts.file_fallback')) }), 'success')
    },
    onUpgradeCompleted: (data: unknown) => {
      const d = data as Record<string, unknown>
      toast(t('global_toasts.upgraded', { file: String(d.file_path ?? t('global_toasts.subtitle_fallback')) }), 'success')
    },
    onWantedSearchCompleted: (data: unknown) => {
      const d = data as Record<string, unknown>
      toast(t('global_toasts.search_complete', { count: Number(d.found ?? 0) }), 'info')
    },
    onRetranslationCompleted: (data: unknown) => {
      const d = data as Record<string, unknown>
      toast(t('global_toasts.retranslated', { count: Number(d.count ?? d.succeeded ?? 0) }), 'success')
    },
    onConfigUpdated: (data: unknown) => {
      void queryClient.invalidateQueries({ queryKey: ['config'] })
      const d = data as Record<string, unknown>
      const keys = d.updated_keys as string[] | undefined
      toast(
        keys
          ? t('global_toasts.config_updated_keys', { keys: keys.join(', ') })
          : t('global_toasts.config_updated'),
        'info'
      )
    },
  })

  return null
}

function StudioNavigation({ mobile = false }: { mobile?: boolean }) {
  const { data } = useConfig()
  const enabled = data?.studio_enabled === true
  return mobile ? <BottomNav studio={enabled} /> : <IconSidebar studio={enabled} />
}

/** Applies the persisted interface_language setting to the i18n runtime once
 *  the config loads, so the stored setting and the rendered language cannot
 *  drift apart (they were previously two disconnected sources of truth). */
function InterfaceLanguageSync() {
  const { i18n } = useTranslation()
  const { data: config } = useConfig()

  useEffect(() => {
    const lang = (config as Record<string, unknown> | undefined)?.interface_language
    if ((lang === 'de' || lang === 'en') && !i18n.language?.startsWith(lang)) {
      i18n.changeLanguage(lang)
    }
  }, [config, i18n])

  return null
}

/** Renders no UI -- just registers global keyboard shortcuts inside BrowserRouter context. */
function GlobalShortcuts({ onToggleShortcutsModal }: { onToggleShortcutsModal: () => void }) {
  useKeyboardShortcuts({ onToggleShortcutsModal })
  return null
}

/** Renders the first-run wizard modal when the backend says it hasn't been
 *  completed and the user hasn't postponed it within the last 7 days.
 *
 *  The onboarding wizard at /onboarding now contains its own performance
 *  step backed by the same /system/setup/complete endpoint, so this modal is
 *  only a fallback for users who skipped onboarding — never stack it on top
 *  of the onboarding flow itself. */
function FirstRunWizardMount() {
  const location = useLocation()
  const { data: setupStatus } = useSetupStatus()
  const { data: onboardingStatus, isLoading: onboardingLoading } = useOnboardingStatus()
  const [wizardOpen, setWizardOpen] = useState(false)
  const onWizard = location.pathname === '/onboarding'
  const firstRun = isFirstRun(onboardingStatus, setupStatus)
  const openOnboarding = shouldOpenOnboarding(onboardingStatus, setupStatus, location.pathname)

  useEffect(() => {
    if (firstRun) markOnboardingPending()
    else if (onboardingStatus?.completed) clearOnboardingPending()
  }, [firstRun, onboardingStatus?.completed])

  useEffect(() => {
    // The wizard has its own performance step: close the modal there, so that
    // it cannot come back afterwards and overwrite the choice.
    if (onWizard) setWizardOpen(false)
    else if (!onboardingLoading && !firstRun && shouldShowWizard(setupStatus)) setWizardOpen(true)
  }, [setupStatus, onWizard, onboardingLoading, firstRun])

  // A fresh install gets the full setup wizard, not just the scheduler modal.
  if (openOnboarding) return <Navigate to="/onboarding" replace />
  if (!wizardOpen || onWizard) return null
  return <FirstRunWizard onClose={() => setWizardOpen(false)} />
}

function AppInner({
  searchOpen,
  setSearchOpen,
  shortcutsModalOpen,
  toggleShortcutsModal,
  closeShortcutsModal,
}: {
  searchOpen: boolean
  setSearchOpen: (v: boolean) => void
  shortcutsModalOpen: boolean
  toggleShortcutsModal: () => void
  closeShortcutsModal: () => void
}) {
  const location = useLocation()
  const { t } = useTranslation('common')
  const isAuthRoute = location.pathname === '/setup' || location.pathname === '/login'
  const whatsNew = useWhatsNew()
  // Don't stack the What's-New modal on top of the first-run wizard — the wizard
  // (z-50) would intercept its clicks. Suppress What's-New while the wizard is
  // due; once it's completed or postponed, shouldShowWizard() flips false and
  // What's-New shows on the next render (sequential, never overlapping).
  const { data: setupStatus } = useSetupStatus()
  const wizardActive = shouldShowWizard(setupStatus)
  // Until the setup status has actually loaded, wizardActive is false (from
  // undefined) — showing What's-New in that window makes it flicker for a frame
  // before the first-run wizard takes over. Gate on the status being known.
  const setupLoaded = setupStatus !== undefined
  // The setup wizard stands alone: no navigation, shortcuts or other modals.
  const isWizardRoute = location.pathname === '/onboarding'

  useEffect(() => {
    if (isWizardRoute && searchOpen) setSearchOpen(false)
  }, [isWizardRoute, searchOpen, setSearchOpen])

  return (
    <>
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:absolute focus:top-4 focus:left-4 focus:z-[100] focus:px-4 focus:py-2 focus:rounded"
        style={{ backgroundColor: 'var(--accent)', color: '#fff' }}
      >
        {t('skip_to_main_content')}
      </a>
      {!isAuthRoute && <InterfaceLanguageSync />}
      <GlobalWebSocketListener />
      {!isWizardRoute && <GlobalShortcuts onToggleShortcutsModal={toggleShortcutsModal} />}
      {isAuthRoute ? (
        <AnimatedRoutes />
      ) : isWizardRoute ? (
        <>
          <DatabaseGuardBanner />
          <main id="main-content" className="min-h-screen">
            <AnimatedRoutes />
          </main>
        </>
      ) : (
        <div className="flex flex-col min-h-screen">
          <DatabaseGuardBanner />
          <RestorePausedBanner />
          <UpdateBanner />
          <WhatsNewModal open={whatsNew.open && !wizardActive && setupLoaded} version={whatsNew.version} onDismiss={whatsNew.dismiss} />
          <UsageStatsConsentGate enabled={setupLoaded && !wizardActive && !whatsNew.open} />
          <div className="flex flex-1 min-h-0">
            <StudioNavigation />
            {/* min-h-screen kept intentionally: avoids content reflow when the banner is dismissed */}
            <main
              id="main-content"
              // 16px side gutter on phones, the original 32px from md up.
              className="flex-1 min-w-0 min-h-screen main-content-area px-4 pt-6 pb-[60px] md:px-8"
              style={{ maxWidth: '1680px' }}
            >
              <AnimatedRoutes />
            </main>
            <StatusBar />
            <StudioNavigation mobile />
          </div>
        </div>
      )}
      {!isAuthRoute && !isWizardRoute && (
        <>
          <GlobalSearchModal open={searchOpen} onOpenChange={setSearchOpen} />
          <QuickActionsFAB />
          <KeyboardShortcutsModal open={shortcutsModalOpen} onClose={closeShortcutsModal} />
        </>
      )}
      {!isAuthRoute && <FirstRunWizardMount />}
      <ToastContainer />
    </>
  )
}

function App() {
  const [searchOpen, setSearchOpen] = useState(false)
  const [shortcutsModalOpen, setShortcutsModalOpen] = useState(false)

  const handleKeyDown = useCallback((e: KeyboardEvent) => {
    if (e.key === 'k' && (e.metaKey || e.ctrlKey)) {
      e.preventDefault()
      setSearchOpen((prev) => !prev)
    }
  }, [])

  useEffect(() => {
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [handleKeyDown])

  const toggleShortcutsModal = useCallback(() => {
    setShortcutsModalOpen((prev) => !prev)
  }, [])

  const closeShortcutsModal = useCallback(() => {
    setShortcutsModalOpen(false)
  }, [])

  return (
    <QueryClientProvider client={queryClient}>
      <WebSocketProvider>
      <BrowserRouter basename={basePath || undefined}>
        <AppInner
          searchOpen={searchOpen}
          setSearchOpen={setSearchOpen}
          shortcutsModalOpen={shortcutsModalOpen}
          toggleShortcutsModal={toggleShortcutsModal}
          closeShortcutsModal={closeShortcutsModal}
        />
      </BrowserRouter>
      </WebSocketProvider>
    </QueryClientProvider>
  )
}

export default App
