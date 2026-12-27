import { TaskStatus } from '@/components/activity/TaskStatus'
import React from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import type { TFunction } from 'i18next'
import {
  useProviders,
  useHealth,
  useDetailedHealth,
  useCleanupStats,
  useRefreshWanted,
  useStartWantedBatch,
  useWantedBatchStatus,
  useWantedSummary,
} from '@/hooks/useApi'
import type { DetailedSubsystem } from '@/api/health'
import { useQuery } from '@tanstack/react-query'
import { getActionStats } from '@/api/system/statistics'
import { useConfig } from '@/hooks/useApi'
import { useRunningTasks } from '@/hooks/useRunningTasks'
import { SCHEDULER_PATH, TASK_PATHS } from '@/components/layout/RunningTasks'
import { formatBytes } from '@/lib/diskUtils'
import { formatProviderName, formatNumber } from '@/lib/utils'
import i18n from '@/i18n'

// ─── Shared panel shell ───────────────────────────────────────────────────────

interface PanelProps {
  readonly testId: string
  readonly title: string
  readonly children: React.ReactNode
}

function Panel({ testId, title, children }: PanelProps) {
  return (
    <div
      data-testid={testId}
      className="break-inside-avoid"
      style={{
        padding: '10px 14px',
        borderBottom: '1px solid var(--border)',
      }}
    >
      <div
        style={{
          fontSize: '9px',
          fontWeight: 700,
          color: 'var(--text-muted)',
          textTransform: 'uppercase',
          letterSpacing: '0.5px',
          marginBottom: '8px',
        }}
      >
        {title}
      </div>
      {children}
    </div>
  )
}

// ─── Running now ──────────────────────────────────────────────────────────────

const RUNNING_ROWS = 5

/** What Sublarr is doing this second: translating, repairing, searching … with progress. */
function RunningNowPanel() {
  const { t } = useTranslation('dashboard')
  const { t: tc } = useTranslation('common')
  const { data, isPending, isError } = useRunningTasks()
  const tasks = data?.tasks ?? []
  const shown = tasks.slice(0, RUNNING_ROWS)

  return (
    <Panel testId="panel-running" title={t('sidebar.running')}>
      <TaskStatus loading={isPending} error={isError} partial={data?.partial}
        empty={!tasks.length ? t('sidebar.runningIdle') : undefined} />
      {tasks.length > 0 && (
        shown.map((task) => {
          const pct = task.total ? Math.min(100, Math.round(((task.done ?? 0) / task.total) * 100)) : null
          return (
            <Link
              key={task.id}
              data-testid={`running-${task.id}`}
              to={TASK_PATHS[task.id] ?? SCHEDULER_PATH}
              style={{ display: 'block', textDecoration: 'none', marginBottom: '6px' }}
            >
              <div style={{ display: 'flex', alignItems: 'center', gap: '7px', fontSize: '12px' }}>
                <span
                  style={{
                    width: 6,
                    height: 6,
                    borderRadius: '50%',
                    background: 'var(--accent)',
                    animation: 'dotGlow 1.5s ease-in-out infinite',
                    flexShrink: 0,
                  }}
                />
                <span style={{ flex: 1, color: 'var(--text-secondary)' }}>
                  {tc(`running_tasks.task.${task.id}`, { defaultValue: task.id })}
                  {task.dry_run && ` (${tc('running_tasks.dry_run')})`}
                </span>
                <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
                  {task.total ? `${task.done ?? 0}/${task.total}` : ''}
                </span>
              </div>
              {pct !== null && (
                <div style={{ height: 3, background: 'var(--bg-elevated)', borderRadius: 2, marginTop: 3 }}>
                  <div style={{ width: `${pct}%`, height: '100%', background: 'var(--accent)', borderRadius: 2 }} />
                </div>
              )}
            </Link>
          )
        })
      )}
      {tasks.length > RUNNING_ROWS && (
        <span style={{ fontSize: '11px', color: 'var(--text-muted)' }}>
          {tc('running_tasks.more', { count: tasks.length - RUNNING_ROWS })}
        </span>
      )}
    </Panel>
  )
}

// ─── Provider Health Panel ────────────────────────────────────────────────────

interface ProviderStatus {
  name: string
  enabled: boolean
  healthy: boolean
  stats?: { success_rate?: number; auto_disabled?: boolean }
  circuit_breaker_state?: string
  throttled_until?: string | null
  throttle_reason?: string | null
}

function getProviderVisual(p: ProviderStatus): {
  dot: string
  dotColor: string
  label: string
  labelColor: string
  sortKey: number
} {
  const cbState = p.circuit_breaker_state ?? 'closed'
  const isThrottled = !!p.throttled_until
  const isAutoDisabled = !!p.stats?.auto_disabled

  if (isAutoDisabled || (p.throttle_reason === 'auto_disabled')) {
    return { dot: '✕', dotColor: 'var(--error)', label: i18n.t('common:texts.dashboardSidebar.disabled'), labelColor: 'var(--error)', sortKey: 0 }
  }
  if (cbState === 'open') {
    return { dot: '◆', dotColor: 'var(--warning)', label: i18n.t('common:texts.dashboardSidebar.circuitOpen'), labelColor: 'var(--warning)', sortKey: 1 }
  }
  if (isThrottled && p.throttle_reason === 'rate_limited') {
    return { dot: '◆', dotColor: 'var(--warning)', label: '', labelColor: 'var(--warning)', sortKey: 2 }
  }
  if (cbState === 'half_open') {
    return { dot: '◆', dotColor: 'var(--warning)', label: i18n.t('common:texts.dashboardSidebar.recovering'), labelColor: 'var(--warning)', sortKey: 3 }
  }

  // Dot color reflects connectivity health (reachable, no failure streak) —
  // NOT the lifetime download-conversion rate. A provider with few downloads
  // is still "green" as long as it responds; the percentage is shown as a
  // separate, tooltipped figure.
  const pct = Math.round((p.stats?.success_rate ?? 0) * 100)
  const isHealthy = p.healthy !== false
  return {
    dot: '●',
    dotColor: isHealthy ? 'var(--success)' : 'var(--error)',
    label: `${pct}%`,
    labelColor: 'var(--text-muted)',
    sortKey: isHealthy ? 10 : 5,
  }
}

function ThrottleCountdown({ until }: { until: string }) {
  const { t: tText } = useTranslation('common')
  const [remaining, setRemaining] = React.useState(0)

  React.useEffect(() => {
    const target = new Date(until).getTime()
    const tick = () => setRemaining(Math.max(0, Math.round((target - Date.now()) / 1000)))
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [until])

  if (remaining <= 0) return null
  return <span style={{ fontSize: '11px', color: 'var(--warning)' }}>{tText('texts.dashboardSidebar.throttled')} {remaining}s</span>
}

function ProviderHealthPanel() {
  const { t } = useTranslation('dashboard')
  const { data: providersData, isLoading } = useProviders()
  const allEnabled = (providersData?.providers ?? []).filter((p: ProviderStatus) => p.enabled) as ProviderStatus[]

  // Sort: problems first, then by success rate descending. Show ALL enabled
  // providers — a hidden tail made the panel disagree with the Services
  // panel's "N/N active" count.
  const providers = [...allEnabled].sort((a, b) => {
    const va = getProviderVisual(a)
    const vb = getProviderVisual(b)
    if (va.sortKey !== vb.sortKey) return va.sortKey - vb.sortKey
    return ((b.stats?.success_rate ?? 0) - (a.stats?.success_rate ?? 0))
  })

  if (isLoading) {
    return (
      <Panel testId="panel-providers" title={t('sidebar.providers')}>
        {[1, 2, 3].map((i) => (
          <div
            key={i}
            style={{
              height: '16px',
              background: 'var(--bg-elevated)',
              borderRadius: '4px',
              marginBottom: '4px',
            }}
          />
        ))}
      </Panel>
    )
  }

  return (
    <Panel testId="panel-providers" title={t('sidebar.providers')}>
      {providers.map((p) => {
        const vis = getProviderVisual(p)
        return (
          <div
            key={p.name}
            style={{ display: 'flex', alignItems: 'center', gap: '7px', marginBottom: '5px' }}
          >
            <span
              data-testid={`provider-dot-${p.name}`}
              data-healthy={String(p.healthy)}
              style={{
                width: vis.dot === '●' ? 6 : 'auto',
                height: vis.dot === '●' ? 6 : 'auto',
                borderRadius: vis.dot === '●' ? '50%' : undefined,
                background: vis.dot === '●' ? vis.dotColor : undefined,
                color: vis.dotColor,
                fontSize: vis.dot !== '●' ? '10px' : undefined,
                lineHeight: 1,
                flexShrink: 0,
              }}
            >
              {vis.dot !== '●' ? vis.dot : ''}
            </span>
            <span style={{ flex: 1, fontSize: '12px', color: 'var(--text-secondary)' }}>
              {formatProviderName(p.name)}
            </span>
            {p.throttled_until && p.throttle_reason === 'rate_limited' ? (
              <ThrottleCountdown until={p.throttled_until} />
            ) : (
              <span
                style={{ fontSize: '11px', color: vis.labelColor }}
                title={vis.label.endsWith('%') ? t('sidebar.successRateTooltip') : undefined}
              >
                {vis.label}
              </span>
            )}
          </div>
        )
      })}
    </Panel>
  )
}

// ─── Service Status Panel ─────────────────────────────────────────────────────

function formatServiceName(key: string): string {
  const name = key.includes(':') ? key.split(':').slice(1).join(':') : key
  return name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

/** The health route sends these names and states in English. */
function serviceName(key: string, t: TFunction): string {
  if (key === 'media_servers') return t('sidebar.service.mediaServers')
  if (key === 'providers') return t('sidebar.service.providers')
  return formatServiceName(key)
}

const SERVICE_STATES: ReadonlyArray<readonly [RegExp, string, readonly string[]]> = [
  [/^none configured$/, 'noneConfigured', []],
  [/^error$/, 'serviceError', []],
  [/^(\d+)\/(\d+) healthy$/, 'healthyOf', ['healthy', 'total']],
  [/^healthy \((\d+)\/(\d+) active\)$/, 'providersHealthy', ['active', 'total']],
  [/^degraded \((\d+)\/(\d+) active\)$/, 'providersDegraded', ['active', 'total']],
  [/^unhealthy: (.*)$/, 'unhealthy', ['message']],
]

/** An unknown state (e.g. a server's own version string) passes through. */
function serviceState(status: string, t: TFunction): string {
  for (const [pattern, key, names] of SERVICE_STATES) {
    const match = pattern.exec(status)
    if (match) {
      const values = Object.fromEntries(names.map((name, i) => [name, match[i + 1]]))
      return t(`sidebar.service.${key}`, values)
    }
  }
  return status
}

function ServiceStatusPanel() {
  const { t } = useTranslation('dashboard')
  const { data: health, isLoading } = useHealth()

  if (isLoading || !health?.services) {
    return (
      <Panel testId="panel-services" title={t('sidebar.services')}>
        {[1, 2, 3].map((i) => (
          <div
            key={i}
            style={{
              height: '16px',
              background: 'var(--bg-elevated)',
              borderRadius: '4px',
              marginBottom: '4px',
            }}
          />
        ))}
      </Panel>
    )
  }

  return (
    <Panel testId="panel-services" title={t('sidebar.services')}>
      {Object.entries(health.services as Record<string, string>).map(([name, status]) => {
        const isNotConfigured = status === 'not configured'
        const isError =
          !isNotConfigured &&
          ['error', 'fail', 'failed', 'disconnected'].includes(status as string)
        const isOk = !isNotConfigured && !isError
        const dotColor = isOk
          ? 'var(--success)'
          : isNotConfigured
            ? 'var(--text-muted)'
            : 'var(--error)'

        return (
          <div
            key={name}
            style={{ display: 'flex', alignItems: 'center', gap: '7px', marginBottom: '5px' }}
          >
            <span
              data-testid={`service-dot-${name}`}
              style={{
                width: 6,
                height: 6,
                borderRadius: '50%',
                background: dotColor,
                flexShrink: 0,
              }}
            />
            <span style={{ flex: 1, fontSize: '12px', color: 'var(--text-secondary)' }}>
              {serviceName(name, t)}
            </span>
            <span
              style={{ fontSize: '11px', color: isOk ? 'var(--text-muted)' : 'var(--error)' }}
            >
              {isNotConfigured ? '—' : typeof status === 'string' ? serviceState(status, t) : 'OK'}
            </span>
          </div>
        )
      })}
    </Panel>
  )
}

// ─── System Health Panel (from /health/detailed) ─────────────────────────────

interface HealthRow {
  key: string
  label: string
  healthy: boolean
  detail: string
}

function buildHealthRows(
  subsystems: Record<string, DetailedSubsystem>,
  t: (key: string, opts?: Record<string, unknown>) => string,
): HealthRow[] {
  const rows: HealthRow[] = []

  const db = subsystems.database
  if (db) {
    rows.push({
      key: 'database',
      label: t('sidebar.healthDatabase'),
      healthy: db.healthy,
      detail: db.healthy
        ? [db.backend, db.size_bytes ? formatBytes(db.size_bytes) : '']
            .filter(Boolean)
            .join(' · ')
        : db.message ?? '',
    })
  }

  const migrations = subsystems.database_migrations
  if (migrations) {
    rows.push({
      key: 'database_migrations',
      label: t('sidebar.healthMigrations'),
      healthy: migrations.healthy,
      detail: migrations.message ?? '',
    })
  }

  for (const diskKey of ['disk_config', 'disk_media'] as const) {
    const disk = subsystems[diskKey]
    if (disk && disk.percent !== undefined) {
      rows.push({
        key: diskKey,
        label: diskKey === 'disk_config' ? t('sidebar.healthDiskConfig') : t('sidebar.healthDiskMedia'),
        healthy: disk.healthy,
        detail: `${Math.round(disk.percent)}%${disk.free_bytes ? ` · ${formatBytes(disk.free_bytes)} ${t('sidebar.healthFree')}` : ''}`,
      })
    }
  }

  const arr = subsystems.arr_connectivity
  if (arr) {
    for (const inst of arr.sonarr ?? []) {
      rows.push({
        key: `sonarr-${inst.instance_name}`,
        label: `Sonarr · ${inst.instance_name}`,
        healthy: inst.healthy,
        detail: inst.healthy ? t('sidebar.healthConnected') : inst.message,
      })
    }
    for (const inst of arr.radarr ?? []) {
      rows.push({
        key: `radarr-${inst.instance_name}`,
        label: `Radarr · ${inst.instance_name}`,
        healthy: inst.healthy,
        detail: inst.healthy ? t('sidebar.healthConnected') : inst.message,
      })
    }
  }

  const ms = subsystems.media_servers
  for (const inst of ms?.instances ?? []) {
    rows.push({
      key: `ms-${inst.type}-${inst.name}`,
      label: inst.name || inst.type,
      healthy: inst.healthy,
      detail: inst.healthy ? t('sidebar.healthConnected') : inst.message,
    })
  }

  return rows
}

function SystemHealthPanel() {
  const { t } = useTranslation('dashboard')
  const { data: detailed, isLoading } = useDetailedHealth()

  if (isLoading || !detailed?.subsystems) {
    return (
      <Panel testId="panel-system-health" title={t('sidebar.systemHealth')}>
        {[1, 2].map((i) => (
          <div
            key={i}
            style={{
              height: '16px',
              background: 'var(--bg-elevated)',
              borderRadius: '4px',
              marginBottom: '4px',
            }}
          />
        ))}
      </Panel>
    )
  }

  const rows = buildHealthRows(detailed.subsystems, t)
  const unhealthy = detailed.status === 'unhealthy'
  const degraded = detailed.status !== 'healthy'

  return (
    <Panel testId="panel-system-health" title={t('sidebar.systemHealth')}>
      {degraded && (
        <div
          data-testid={unhealthy ? 'system-health-unhealthy' : 'system-health-degraded'}
          style={{
            fontSize: '10px',
            fontWeight: 600,
            color: unhealthy ? 'var(--error)' : 'var(--warning)',
            marginBottom: '6px',
          }}
        >
          {unhealthy ? t('sidebar.healthUnhealthy') : t('sidebar.healthDegraded')}
        </div>
      )}
      {rows.map((row) => (
        <div
          key={row.key}
          style={{ display: 'flex', alignItems: 'center', gap: '7px', marginBottom: '5px' }}
        >
          <span
            data-testid={`health-dot-${row.key}`}
            data-healthy={String(row.healthy)}
            style={{
              width: 6,
              height: 6,
              borderRadius: '50%',
              background: row.healthy ? 'var(--success)' : 'var(--error)',
              flexShrink: 0,
            }}
          />
          <span style={{ flex: 1, fontSize: '12px', color: 'var(--text-secondary)' }}>
            {row.label}
          </span>
          <span
            title={row.detail}
            style={{
              fontSize: '11px',
              color: row.healthy ? 'var(--text-muted)' : 'var(--error)',
              maxWidth: '110px',
              overflow: 'hidden',
              textOverflow: 'ellipsis',
              whiteSpace: 'nowrap',
            }}
          >
            {row.detail}
          </span>
        </div>
      ))}
    </Panel>
  )
}

// ─── Disk Space Panel ─────────────────────────────────────────────────────────

function DiskSpacePanel() {
  const { t } = useTranslation('dashboard')
  const { data: stats, isLoading } = useCleanupStats()

  return (
    <Panel testId="panel-disk" title={t('sidebar.disk')}>
      {isLoading || !stats ? (
        <div
          style={{ height: '32px', background: 'var(--bg-elevated)', borderRadius: '4px' }}
        />
      ) : (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '6px' }}>
            <div style={{ textAlign: 'center' }}>
              <div
                data-testid="disk-total-files"
                style={{
                  fontSize: '16px',
                  fontWeight: 700,
                  color: 'var(--text-primary)',
                  fontFamily: 'var(--font-mono)',
                }}
              >
                {formatNumber(stats.total_files)}
              </div>
              <div
                style={{
                  fontSize: '9px',
                  color: 'var(--text-muted)',
                  textTransform: 'uppercase',
                }}
              >
                {t('sidebar.diskFiles')}
              </div>
            </div>
            <div style={{ textAlign: 'center' }}>
              <div
                style={{
                  fontSize: '16px',
                  fontWeight: 700,
                  color:
                    stats.duplicate_files > 0 ? 'var(--warning)' : 'var(--text-primary)',
                  fontFamily: 'var(--font-mono)',
                }}
              >
                {formatNumber(stats.duplicate_files)}
              </div>
              <div
                style={{
                  fontSize: '9px',
                  color: 'var(--text-muted)',
                  textTransform: 'uppercase',
                }}
              >
                {t('sidebar.diskDuplicates')}
              </div>
            </div>
          </div>
          {stats.potential_savings_bytes > 0 && (
            <div
              style={{ fontSize: '10px', color: 'var(--success)', textAlign: 'center' }}
            >
              {formatBytes(stats.potential_savings_bytes)} {t('sidebar.diskSavings')}
            </div>
          )}
        </>
      )}
    </Panel>
  )
}

// ─── Quick Actions Panel ──────────────────────────────────────────────────────

function QuickActionsPanel() {
  const { t } = useTranslation('dashboard')
  const { data: wantedSummary } = useWantedSummary()
  const { data: batchStatus } = useWantedBatchStatus()
  const refreshWanted = useRefreshWanted()
  const startBatch = useStartWantedBatch()

  const isScanning = refreshWanted.isPending || Boolean(wantedSummary?.scan_running)
  const isBatching = startBatch.isPending || Boolean(batchStatus?.running)

  const btnStyle = (disabled: boolean): React.CSSProperties => ({
    width: '100%',
    padding: '6px 10px',
    marginBottom: '4px',
    fontSize: '11px',
    fontWeight: 500,
    borderRadius: '6px',
    border: '1px solid var(--border)',
    background: 'var(--bg-primary)',
    color: disabled ? 'var(--text-muted)' : 'var(--text-secondary)',
    cursor: disabled ? 'not-allowed' : 'pointer',
    opacity: disabled ? 0.6 : 1,
    textAlign: 'left' as const,
  })

  return (
    <Panel testId="panel-actions" title={t('sidebar.actions')}>
      <button
        data-testid="btn-scan-library"
        disabled={isScanning}
        onClick={() => refreshWanted.mutate(undefined)}
        style={btnStyle(isScanning)}
      >
        {isScanning ? t('sidebar.scanning') : t('sidebar.scanLibrary')}
      </button>
      <button
        data-testid="btn-batch-search"
        disabled={isBatching}
        onClick={() => startBatch.mutate(undefined)}
        style={btnStyle(isBatching)}
      >
        {isBatching ? t('sidebar.searching') : t('sidebar.batchSearch')}
      </button>
      <Link
        data-testid="link-wanted"
        to="/wanted"
        style={{
          ...btnStyle(false),
          display: 'block',
          textDecoration: 'none',
          marginBottom: '4px',
        }}
      >
        {t('sidebar.wantedList')}
      </Link>
      <Link
        data-testid="link-logs"
        to="/activity"
        style={{
          ...btnStyle(false),
          display: 'block',
          textDecoration: 'none',
        }}
      >
        {t('sidebar.viewLogs')}
      </Link>
    </Panel>
  )
}

// ─── Repair Panel (only when repairs are switched on or have happened) ────────

/** Settings whose switch means "Sublarr repairs or cleans up on its own". */
const REPAIR_SWITCHES = [
  'subtitle_automation_enabled',
  'embedded_extract_remove_from_container',
  'cleanup_foreign_tracks_default',
  'embedded_sweep_allow_extract',
  'embedded_sweep_allow_remove',
  'audio_cleanup_allow_remove',
  'sign_cue_auto_clean',
] as const
const REPAIR_GROUPS = new Set(['repair', 'cleanup'])

function RepairPanel() {
  const { t } = useTranslation('dashboard')
  const { data: config } = useConfig()
  const { data: stats } = useQuery({
    queryKey: ['statistics', 'activity', '30d'],
    queryFn: () => getActionStats('30d'),
    staleTime: 60_000,
  })
  const rows = (stats?.by_action ?? []).filter((r) => !r.legacy && REPAIR_GROUPS.has(r.group))
  const done = rows.reduce((sum, r) => sum + r.count - r.failed, 0)
  const failed = rows.reduce((sum, r) => sum + r.failed, 0)
  const switchedOn = REPAIR_SWITCHES.some((key) => (config as Record<string, unknown> | undefined)?.[key] === true)
  // A library that never switched anything on and has nothing repaired does not need the panel.
  if (!switchedOn && done + failed === 0) return null

  return (
    <Panel testId="panel-repair" title={t('sidebar.repair')}>
      <div style={{ display: 'flex', gap: '14px', fontSize: '12px', marginBottom: '6px' }}>
        <span>
          <strong style={{ color: 'var(--text-primary)' }}>{formatNumber(done)}</strong>{' '}
          <span style={{ color: 'var(--text-muted)' }}>{t('sidebar.repairDone')}</span>
        </span>
        <span>
          <strong style={{ color: failed > 0 ? 'var(--error)' : 'var(--text-primary)' }}>{formatNumber(failed)}</strong>{' '}
          <span style={{ color: 'var(--text-muted)' }}>{t('sidebar.repairFailed')}</span>
        </span>
      </div>
      <Link to="/repair" style={{ fontSize: '11px', color: 'var(--accent)', textDecoration: 'none' }}>
        {t('sidebar.repairOpen')} →
      </Link>
    </Panel>
  )
}

// ─── DashboardSidebar ─────────────────────────────────────────────────────────

export function DashboardSidebar() {
  return (
    <div
      data-testid="dashboard-sidebar"
      className="w-full md:w-[260px] lg:w-[560px] shrink-0 flex flex-col lg:block lg:columns-2 lg:gap-0 overflow-hidden lg:overflow-y-auto"
      style={{
        background: 'var(--bg-surface)',
        border: '1px solid var(--border)',
        borderRadius: 'var(--radius-lg)',
      }}
    >
      <RunningNowPanel />
      <ProviderHealthPanel />
      <ServiceStatusPanel />
      <SystemHealthPanel />
      <DiskSpacePanel />
      <RepairPanel />
      <QuickActionsPanel />
    </div>
  )
}
