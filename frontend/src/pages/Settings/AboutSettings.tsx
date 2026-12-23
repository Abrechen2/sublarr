import { Heart, Github, AlertCircle, Info, MessageCircle, Users, Sparkles, BarChart3 } from 'lucide-react'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useUsageStatsConsent } from '@/hooks/useUsageStatsConsent'
import { UsageStatsTransparency } from '@/components/usage-stats/UsageStatsTransparency'
import { UsageStatsLegalNote } from '@/components/usage-stats/UsageStatsLegalNote'
import { WhatsNewModal } from '@/components/layout/WhatsNewModal'
import { WHATS_NEW, versionKey } from '@/content/whatsNew'
import { useTranslation } from 'react-i18next'
import { SettingsDetailLayout } from '@/components/settings/SettingsDetailLayout'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { FormLayout } from '@/components/settings/layouts'
import type { FormSectionDef } from '@/components/settings/layouts'
import { getHealth } from '@/api/client'
import { AbrechenCredit } from '@/components/brand/AbrechenCredit'

// Settings Template B (FormLayout) — Codex-named reference for an info-heavy
// page. titleKeys reuse the existing about_page.*_title strings (the
// section heading and the TOC entry should always read the same).
const SECTIONS: readonly FormSectionDef[] = [
  { id: 'version',   titleKey: 'about_page.version_title' },
  { id: 'support',   titleKey: 'about_page.support_title' },
  { id: 'community', titleKey: 'about_page.community_title' },
]

// ─── Component ────────────────────────────────────────────────────────────────

export function AboutSettings() {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { data: health } = useQuery({
    queryKey: ['health'],
    queryFn: getHealth,
    staleTime: 60_000,
  })

  const version = health?.version ?? '—'
  const { consent: usageConsent, setConsent: setUsageConsent } = useUsageStatsConsent()
  const [showWhatsNew, setShowWhatsNew] = useState(false)
  const wnVersion = versionKey(health?.version) ?? Object.keys(WHATS_NEW).slice(-1)[0] ?? null

  return (
    <SettingsDetailLayout
      title={t('about_page.title')}
      subtitle={t('about_page.subtitle')}
    >
      <div data-testid="about-settings">
        <FormLayout sections={SECTIONS}>

        {/* ── Version ───────────────────────────────────────────────────── */}
        <section id="version" data-testid="settings.about.section-version">
        <div data-testid="section-version">
          <SettingsSection
            title={t('about_page.version_title')}
            description={t('about_page.version_desc')}
            icon={<Info size={16} style={{ color: 'var(--accent)' }} />}
          >
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 12,
                padding: '10px 14px',
                background: 'var(--bg-elevated)',
                border: '1px solid var(--border)',
                borderRadius: 8,
                width: 'fit-content',
              }}
            >
              <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>Sublarr</span>
              <span
                data-testid="version-badge"
                style={{
                  fontSize: 13,
                  fontWeight: 600,
                  color: 'var(--accent)',
                  fontFamily: 'var(--font-mono, monospace)',
                }}
              >
                {version}
              </span>
              <button
                onClick={() => setShowWhatsNew(true)}
                className="flex items-center gap-1 text-xs font-medium"
                style={{ color: 'var(--accent)' }}
              >
                <Sparkles size={13} /> {tc('whatsnew.title', { version: wnVersion ?? version })}
              </button>
            </div>
            <div className="mt-3">
              <AbrechenCredit />
            </div>
            <p className="mt-3 text-xs" style={{ color: 'var(--text-secondary)' }}>
              {tc('about.more_title')}{' '}
              <a
                href={tc('about.finalarr_url')}
                target="_blank"
                rel="noopener noreferrer"
                className="font-medium"
                style={{ color: 'var(--accent)' }}
              >
                {tc('about.finalarr_name')}
              </a>
              {' – '}
              {tc('about.finalarr_desc')}
            </p>
          </SettingsSection>

          {/* ── Usage statistics (opt-in, pseudonymous) ─────────────────── */}
          <SettingsSection
            title={tc('usageStats.settingLabel')}
            description={tc('usageStats.body')}
            icon={<BarChart3 size={16} style={{ color: 'var(--accent)' }} />}
          >
            <label
              className="flex items-center gap-3 cursor-pointer"
              style={{ width: 'fit-content' }}
            >
              <input
                type="checkbox"
                data-testid="usage-stats-toggle"
                checked={usageConsent === 'granted'}
                onChange={(e) => setUsageConsent(e.target.checked ? 'granted' : 'denied')}
                className="h-4 w-4 rounded"
                style={{ accentColor: 'var(--accent)' }}
              />
              <span className="text-sm" style={{ color: 'var(--text-primary)' }}>
                {tc('usageStats.settingLabel')}
              </span>
            </label>
            <div className="mt-2">
              <UsageStatsLegalNote />
            </div>
            <UsageStatsTransparency consent={usageConsent} />
          </SettingsSection>
        </div>
        </section>

        {/* ── Links ─────────────────────────────────────────────────────── */}
        <section id="support" data-testid="settings.about.section-support">
        <div data-testid="section-links">
          <SettingsSection
            title={t('about_page.support_title')}
            description={t('about_page.support_desc')}
            icon={<Heart size={16} style={{ color: 'var(--accent)' }} />}
          >
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>

              {/* GitHub Star */}
              <a
                data-testid="link-github"
                href="https://github.com/abrechen2/sublarr"
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 500,
                  color: 'var(--text-primary)',
                  textDecoration: 'none',
                  cursor: 'pointer',
                  transition: 'border-color 0.15s, color 0.15s',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = 'var(--accent)'
                  e.currentTarget.style.color = 'var(--accent)'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = 'var(--border)'
                  e.currentTarget.style.color = 'var(--text-primary)'
                }}
              >
                <Github size={15} />
                {t('about_page.star_github')}
              </a>

              {/* Donate */}
              <a
                data-testid="link-donate"
                href="https://www.paypal.com/donate?hosted_button_id=GLXYTD3FV9Y78"
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  background: 'var(--accent)',
                  border: '1px solid var(--accent)',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 500,
                  color: '#fff',
                  textDecoration: 'none',
                  cursor: 'pointer',
                  transition: 'opacity 0.15s',
                }}
                onMouseEnter={(e) => { e.currentTarget.style.opacity = '0.85' }}
                onMouseLeave={(e) => { e.currentTarget.style.opacity = '1' }}
              >
                <Heart size={15} />
                {t('about_page.donate')}
              </a>

              {/* Report Issue */}
              <a
                data-testid="link-issues"
                href="https://github.com/abrechen2/sublarr/issues"
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 500,
                  color: 'var(--text-primary)',
                  textDecoration: 'none',
                  cursor: 'pointer',
                  transition: 'border-color 0.15s, color 0.15s',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = 'var(--accent)'
                  e.currentTarget.style.color = 'var(--accent)'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = 'var(--border)'
                  e.currentTarget.style.color = 'var(--text-primary)'
                }}
              >
                <AlertCircle size={15} />
                {t('about_page.report_issue')}
              </a>
            </div>
          </SettingsSection>
        </div>
        </section>

        {/* ── Community ─────────────────────────────────────────────────── */}
        <section id="community" data-testid="settings.about.section-community">
        <div data-testid="section-community">
          <SettingsSection
            title={t('about_page.community_title')}
            description={t('about_page.community_desc')}
            icon={<Users size={16} style={{ color: 'var(--accent)' }} />}
          >
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 10 }}>

              {/* Discord */}
              <a
                data-testid="link-discord"
                href="https://discord.gg/WjatsKzHXz"
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 500,
                  color: 'var(--text-primary)',
                  textDecoration: 'none',
                  cursor: 'pointer',
                  transition: 'border-color 0.15s, color 0.15s',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = 'var(--accent)'
                  e.currentTarget.style.color = 'var(--accent)'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = 'var(--border)'
                  e.currentTarget.style.color = 'var(--text-primary)'
                }}
              >
                <MessageCircle size={15} />
                {t('about_page.join_discord')}
              </a>

              {/* Reddit */}
              <a
                data-testid="link-reddit"
                href="https://www.reddit.com/r/Sublarr/"
                target="_blank"
                rel="noopener noreferrer"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: 8,
                  padding: '8px 16px',
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  fontSize: 13,
                  fontWeight: 500,
                  color: 'var(--text-primary)',
                  textDecoration: 'none',
                  cursor: 'pointer',
                  transition: 'border-color 0.15s, color 0.15s',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.borderColor = 'var(--accent)'
                  e.currentTarget.style.color = 'var(--accent)'
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.borderColor = 'var(--border)'
                  e.currentTarget.style.color = 'var(--text-primary)'
                }}
              >
                <Users size={15} />
                {t('about_page.visit_reddit')}
              </a>
            </div>
          </SettingsSection>
        </div>
        </section>

        </FormLayout>
      </div>
      <WhatsNewModal open={showWhatsNew} version={wnVersion} onDismiss={() => setShowWhatsNew(false)} />
    </SettingsDetailLayout>
  )
}
