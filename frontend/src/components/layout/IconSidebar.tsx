import { Clapperboard } from 'lucide-react'
import { NavLink } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LayoutDashboard, BookOpen, Bell, Settings, Search, Trash2, ScrollText, BarChart3, HeartPulse, Server, Wrench } from 'lucide-react'
import { cn } from '@/lib/utils'
import { formatVersion } from '@/lib/version'
import { useHealth, useUpdateInfo } from '@/hooks/useApi'
import { useWantedSummary } from '@/hooks/useWantedApi'
import { SetupHintBadge } from '@/components/settings/SetupHintBadge'
import { ThemeToggle } from '@/components/shared/ThemeToggle'
import { LanguageSwitcher } from '@/components/shared/LanguageSwitcher'

interface NavItem {
  readonly to: string
  readonly labelKey: string
  readonly icon: typeof LayoutDashboard
  readonly testId: string
  readonly showBadge?: boolean
}

const mainNavItems: readonly NavItem[] = [
  { to: '/', labelKey: 'nav.dashboard', icon: LayoutDashboard, testId: 'nav-link-dashboard' },
  { to: '/library', labelKey: 'nav.library', icon: BookOpen, testId: 'nav-link-library' },
  { to: '/wanted', labelKey: 'nav.wanted', icon: Search, testId: 'nav-link-wanted', showBadge: true },
  { to: '/activity', labelKey: 'nav.activity', icon: Bell, testId: 'nav-link-activity' },
  { to: '/repair', labelKey: 'nav.repair', icon: Wrench, testId: 'nav-link-repair' },
  { to: '/studio', labelKey: 'nav.studio', icon: Clapperboard, testId: 'nav-link-studio' },
  { to: '/trash', labelKey: 'nav.trash', icon: Trash2, testId: 'nav-link-trash' },
] as const

const bottomNavItems: readonly NavItem[] = [
  { to: '/statistics', labelKey: 'nav.statistics', icon: BarChart3, testId: 'nav-link-statistics' },
  { to: '/health', labelKey: 'nav.health', icon: HeartPulse, testId: 'nav-link-health' },
  { to: '/providers', labelKey: 'nav.providers', icon: Server, testId: 'nav-link-providers' },
  { to: '/settings', labelKey: 'nav.settings', icon: Settings, testId: 'nav-link-settings' },
  { to: '/logs', labelKey: 'nav.logs', icon: ScrollText, testId: 'nav-link-logs' },
] as const

export function IconSidebar({ studio = false }: { studio?: boolean } = {}) {
  const { t } = useTranslation('common')
  const { data: health } = useHealth()
  const { data: wantedSummary } = useWantedSummary()
  const { data: updateInfo } = useUpdateInfo()
  const hasUpdate = updateInfo?.available === true

  const wantedCount = wantedSummary?.total ?? 0

  return (
    <aside
      data-testid="icon-sidebar"
      className={cn(
        'icon-sidebar',
        'fixed left-0 top-0 h-screen z-40 flex flex-col',
        'w-[48px] hover:w-[220px] transition-[width] duration-200 ease-in-out',
        'overflow-hidden',
        'hidden md:flex'
      )}
      style={{
        backgroundColor: 'var(--bg-primary)',
        borderRight: '1px solid var(--border)',
      }}
    >
      {/* Logo */}
      <div className="sidebar-logo-area flex items-center py-3 shrink-0" style={{ paddingLeft: 0, paddingRight: 0, justifyContent: 'center' }}>
        <img
          data-testid="sidebar-logo"
          src="/logo-192.png"
          alt="Sublarr"
          className="shrink-0 rounded-[8px]"
          style={{ width: 28, height: 28 }}
        />
        <div className="sidebar-label flex flex-col min-w-0 opacity-0 transition-opacity duration-200">
          <span
            className="text-base font-bold tracking-tight truncate"
            style={{ color: 'var(--accent)' }}
          >
            Sublarr
          </span>
          <div className="flex items-center">
            <span
              data-testid="sidebar-version"
              className="text-[10px] truncate"
              style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
            >
              v{health?.version ?? '...'}
            </span>
            {hasUpdate && (
              <span
                data-testid="sidebar-update-chip"
                className="sidebar-label text-[10px] px-1 rounded font-mono ml-1 shrink-0"
                style={{ backgroundColor: 'rgba(251,191,36,0.2)', color: 'rgb(251,191,36)' }}
              >
                ↑ {formatVersion(updateInfo?.latest)}
              </span>
            )}
          </div>
        </div>
      </div>

      {/* Main Navigation */}
      <nav className="flex-1 flex flex-col px-1 py-2">
        {mainNavItems.filter(item => studio || item.to !== '/studio').map((item) => (
          <SidebarNavItem
            key={item.to}
            item={item}
            label={t(item.labelKey)}
            badgeCount={item.showBadge ? wantedCount : 0}
          />
        ))}
      </nav>

      {/* Separator */}
      <div
        data-testid="sidebar-separator"
        className="mx-2"
        style={{ borderTop: '1px solid var(--border)' }}
      />

      {/* Bottom Items */}
      <div className="mt-auto px-1 py-2 shrink-0">
        {bottomNavItems.map((item) => (
          <SidebarNavItem
            key={item.to}
            item={item}
            label={t(item.labelKey)}
            badgeCount={0}
            showUpdateDot={item.to === '/settings' && hasUpdate}
            showSetupHints={item.to === '/settings'}
          />
        ))}
        <div className="flex items-center justify-center gap-1 py-1">
          <LanguageSwitcher />
          <ThemeToggle />
        </div>
      </div>
    </aside>
  )
}

interface SidebarNavItemProps {
  readonly item: NavItem
  readonly label: string
  readonly badgeCount: number
  readonly showUpdateDot?: boolean
  readonly showSetupHints?: boolean
}

function SidebarNavItem({
  item,
  label,
  badgeCount,
  showUpdateDot = false,
  showSetupHints = false,
}: SidebarNavItemProps) {
  const { to, icon: Icon, testId } = item

  return (
    <NavLink
      to={to}
      end={to === '/'}
      data-testid={testId}
      aria-label={label}
      className={({ isActive }) =>
        cn(
          'sidebar-nav-item flex items-center mb-0.5 rounded-md relative',
          'transition-colors duration-100',
          !isActive && 'hover:bg-[rgba(255,255,255,0.04)]'
        )
      }
      style={({ isActive }) => ({
        color: isActive ? 'var(--accent)' : 'var(--text-secondary)',
      })}
    >
      {({ isActive }) => (
        <>
          {/* Active indicator bar */}
          {isActive && (
            <div
              className="absolute left-0 top-[6px] bottom-[6px] w-[3px] rounded-r-sm"
              style={{ backgroundColor: 'var(--accent)' }}
            />
          )}
          <div className="relative shrink-0">
              <Icon size={20} strokeWidth={isActive ? 2.2 : 1.8} />
              {showSetupHints && (
                <SetupHintBadge testId="settings-hint-badge" className="absolute -bottom-1.5 -right-2" />
              )}
              {showUpdateDot && (
                <>
                  <span
                    data-testid="settings-update-dot"
                    className="absolute top-0 right-0 w-2 h-2 rounded-full animate-ping opacity-75"
                    style={{ backgroundColor: 'rgb(251,191,36)' }}
                  />
                  <span
                    className="absolute top-0 right-0 w-2 h-2 rounded-full"
                    style={{ backgroundColor: 'rgb(251,191,36)' }}
                  />
                </>
              )}
            </div>
          <span className="sidebar-label text-[13px] font-medium truncate opacity-0 transition-opacity duration-200">
            {label}
          </span>
          {badgeCount > 0 && (
            <span
              data-testid="wanted-badge"
              className="sidebar-label sidebar-badge text-[10px] font-bold rounded-full opacity-0 transition-opacity duration-200"
              style={{
                backgroundColor: 'var(--warning)',
                color: '#000',
              }}
            >
              {badgeCount > 99 ? '99+' : badgeCount}
            </span>
          )}
        </>
      )}
    </NavLink>
  )
}
