/**
 * WebhooksSection — Read-only display of incoming webhook URLs.
 *
 * Lists Sonarr / Radarr / Jellyfin webhook endpoints with copy-to-clipboard.
 * Used by SystemHooksPage. Extracted from SystemHooksPage.tsx so the same
 * markup is no longer duplicated in an orphan WebhooksPage.tsx and the
 * test for this surface targets one canonical component.
 */
import { Copy, Webhook } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { SettingsSection } from '@/components/settings/SettingsSection'
import { SettingRow } from '@/components/shared/SettingRow'
import { toast } from '@/components/shared/Toast'
import { withBase } from '@/basePath'
import { useInstances } from '@/hooks/useApi'
import { WebhookSecretSection } from './WebhookSecretSection'

const WEBHOOKS = [
  { service: 'Sonarr', hook: 'sonarr', descKey: 'webhooks_page.sonarr_desc' },
  { service: 'Radarr', hook: 'radarr', descKey: 'webhooks_page.radarr_desc' },
  { service: 'Jellyfin', hook: 'jellyfin', descKey: 'webhooks_page.jellyfin_desc' },
] as const

/** One webhook URL with its copy button. */
function WebhookUrlRow({ label, url, testSuffix }: { label: string; url: string; testSuffix: string }) {
  const { t } = useTranslation('settings')
  return (
    <SettingRow label={label}>
      <div className="flex items-center gap-2 min-w-0 font-mono text-xs text-muted">
        <span data-testid={`webhook-url-${testSuffix}`} className="min-w-0 break-all">{url}</span>
        <button
          onClick={() => {
            if (navigator.clipboard) {
              void navigator.clipboard.writeText(url)
            } else {
              const el = document.createElement('textarea')
              el.value = url
              document.body.appendChild(el)
              el.select()
              document.execCommand('copy')
              document.body.removeChild(el)
            }
            toast(t('webhooks_page.copied'))
          }}
          className="p-1 rounded transition-colors hover:opacity-80 text-secondary shrink-0"
          title={t('webhooks_page.copy_url_title')}
          data-testid={`webhook-copy-${testSuffix}`}
        >
          <Copy size={14} />
        </button>
      </div>
    </SettingRow>
  )
}

export function WebhooksSection() {
  const { t } = useTranslation('settings')
  const baseUrl = window.location.origin
  const { data: instances } = useInstances()
  // Per-instance URLs only exist for Sonarr/Radarr and only when there is more than one.
  const instanceUrls = (hook: string): Array<{ name: string; url: string }> => {
    if (hook !== 'sonarr' && hook !== 'radarr') return []
    const names = instances?.[hook] ?? []
    if (names.length < 2) return []
    return names.map((name) => ({ name, url: instances?.webhook_urls[hook][name] ?? '' })).filter((i) => i.url)
  }

  return (
    <div className="space-y-4">
      <WebhookSecretSection />
      {WEBHOOKS.map((w) => {
        // The URL Sonarr/Radarr/Jellyfin must call, prefix included when Sublarr sits behind one.
        const fullUrl = `${baseUrl}${withBase(`/api/v1/webhook/${w.hook}`)}`
        return (
          <SettingsSection
            key={w.service}
            title={w.service}
            description={t(w.descKey)}
            icon={<Webhook size={16} className="text-accent" />}
          >
            <WebhookUrlRow
              label={t('webhooks_page.webhook_url_label')}
              url={fullUrl}
              testSuffix={w.service.toLowerCase()}
            />
            {/* Several instances share ids, so each one needs its own URL (#69). */}
            {instanceUrls(w.hook).map(({ name, url }) => (
              <WebhookUrlRow
                key={name}
                label={name}
                url={`${baseUrl}${withBase(url)}`}
                testSuffix={`${w.hook}-${name}`}
              />
            ))}
          </SettingsSection>
        )
      })}
    </div>
  )
}
