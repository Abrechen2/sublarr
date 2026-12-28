import { serverText } from '@/lib/serverText'
import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import {
  useWhisperBackends, useTestWhisperBackend, useWhisperBackendConfig, useSaveWhisperBackendConfig,
  useWhisperConfig, useSaveWhisperConfig, useWhisperStats,
} from '@/hooks/useApi'
import { Save, Loader2, TestTube, ChevronUp, ChevronDown, Activity, Eye, EyeOff } from 'lucide-react'
import { toast } from '@/components/shared/Toast'
import { Toggle } from '@/components/shared/Toggle'
import { SettingRow } from '@/components/shared/SettingRow'
import type { WhisperBackendInfo, WhisperConfig, WhisperHealthResult, WhisperStats } from '@/lib/types'

const WHISPER_MODEL_INFO = [
  { model: 'tiny', size: '~150MB' },
  { model: 'base', size: '~300MB' },
  { model: 'small', size: '~900MB' },
  { model: 'medium', size: '~3GB' },
  { model: 'large-v2', size: '~6GB' },
  { model: 'large-v3', size: '~6GB' },
  { model: 'distil-large-v3', size: '~1.5GB' },
]

function WhisperBackendCard({
  backend,
  onTest,
  testResult,
}: {
  backend: WhisperBackendInfo
  onTest: () => void
  testResult?: WhisperHealthResult | 'testing'
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const [expanded, setExpanded] = useState(false)
  const [formValues, setFormValues] = useState<Record<string, string>>({})
  const [showPasswords, setShowPasswords] = useState<Record<string, boolean>>({})
  const { data: configData } = useWhisperBackendConfig(expanded ? backend.name : '')
  const saveConfigMut = useSaveWhisperBackendConfig()

  // Load config values when expanded
  useEffect(() => {
    if (configData) {
      setFormValues(configData)
    }
  }, [configData])

  const handleSave = () => {
    saveConfigMut.mutate(
      { name: backend.name, config: formValues },
      {
        onSuccess: () => toast(t('whisper_tab.backend_config_saved')),
        onError: () => toast(t('whisper_tab.backend_config_save_failed'), 'error'),
      }
    )
  }

  return (
    <div
      className="rounded-lg overflow-hidden"
      style={{
        backgroundColor: 'var(--bg-surface)',
        border: '1px solid var(--border)',
      }}
    >
      {/* Header */}
      <button
        onClick={() => setExpanded(!expanded)}
        className="w-full flex items-center justify-between gap-3 p-4 text-left transition-colors"
        style={{ backgroundColor: expanded ? 'var(--bg-surface-hover)' : undefined }}
      >
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 min-w-0">
          <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            {backend.display_name}
          </span>
          <span
            className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-xs font-medium"
            style={{
              backgroundColor: backend.configured ? 'var(--success-bg)' : 'rgba(124,130,147,0.08)',
              color: backend.configured ? 'var(--success)' : 'var(--text-muted)',
            }}
          >
            <span
              className="w-1.5 h-1.5 rounded-full shrink-0"
              style={{ backgroundColor: backend.configured ? 'var(--success)' : 'var(--text-muted)' }}
            />
            {backend.configured ? t('whisper_tab.configured') : t('whisper_tab.not_configured')}
          </span>
          {backend.supports_gpu && (
            <span
              className="px-1.5 py-0.5 rounded text-[10px] font-medium"
              style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}
            >
              GPU
            </span>
          )}
          {backend.supports_language_detection && (
            <span
              className="px-1.5 py-0.5 rounded text-[10px] font-medium"
              style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}
            >
              {t('whisper_tab.language_detection')}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {expanded ? <ChevronUp size={16} style={{ color: 'var(--text-muted)' }} /> : <ChevronDown size={16} style={{ color: 'var(--text-muted)' }} />}
        </div>
      </button>

      {expanded && (
        <div className="px-4 pb-4 space-y-4" style={{ borderTop: '1px solid var(--border)' }}>
          {/* Config form */}
          {backend.config_fields.length > 0 && (
            <div className="space-y-3 pt-3">
              {backend.config_fields.map((field) => (
                <div key={field.key} className="space-y-1">
                  <label className="flex items-center gap-1 text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                    {serverText(field.label)}
                    {field.required && <span style={{ color: 'var(--error)' }}>*</span>}
                  </label>
                  <div className="flex items-center gap-1.5">
                    <input
                      type={field.type === 'password' && !showPasswords[field.key] ? 'password' : field.type === 'number' ? 'number' : 'text'}
                      value={formValues[field.key] === '***configured***' ? '' : (formValues[field.key] ?? field.default ?? '')}
                      onChange={(e) => setFormValues((v) => ({ ...v, [field.key]: e.target.value }))}
                      placeholder={formValues[field.key] === '***configured***' ? t('whisper_tab.configured_placeholder') : field.default || (field.required ? t('whisper_tab.required') : t('whisper_tab.optional'))}
                      className="flex-1 px-2.5 py-1.5 rounded text-xs transition-all duration-150 focus:outline-none"
                      style={{
                        backgroundColor: 'var(--bg-primary)',
                        border: '1px solid var(--border)',
                        color: 'var(--text-primary)',
                        fontFamily: 'var(--font-mono)',
                      }}
                    />
                    {field.type === 'password' && (
                      <button
                        onClick={() => setShowPasswords((p) => ({ ...p, [field.key]: !p[field.key] }))}
                        className="p-1.5 rounded transition-all duration-150"
                        style={{ border: '1px solid var(--border)', color: 'var(--text-muted)', backgroundColor: 'var(--bg-primary)' }}
                        title={showPasswords[field.key] ? t('whisper_tab.hide') : t('whisper_tab.show')}
                      >
                        {showPasswords[field.key] ? <EyeOff size={12} /> : <Eye size={12} />}
                      </button>
                    )}
                  </div>
                  {field.help && (
                    <p className="text-[11px]" style={{ color: 'var(--text-muted)' }}>{serverText(field.help)}</p>
                  )}
                </div>
              ))}
            </div>
          )}

          {backend.config_fields.length === 0 && (
            <div className="pt-2 text-xs" style={{ color: 'var(--text-muted)' }}>
              {t('whisper_tab.no_config_required')}
            </div>
          )}

          {/* Model info for faster_whisper */}
          {backend.name === 'faster_whisper' && (
            <div className="space-y-2 pt-2" style={{ borderTop: '1px solid var(--border)' }}>
              <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                {t('whisper_tab.available_models')}
              </span>
              <div className="rounded overflow-hidden text-xs" style={{ border: '1px solid var(--border)' }}>
                <table className="w-full">
                  <thead>
                    <tr style={{ backgroundColor: 'var(--bg-primary)' }}>
                      <th className="text-left px-3 py-1.5 font-medium" style={{ color: 'var(--text-secondary)' }}>{tc('ui.model')}</th>
                      <th className="text-left px-3 py-1.5 font-medium" style={{ color: 'var(--text-secondary)' }}>{t('whisper_tab.approx_size')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {WHISPER_MODEL_INFO.map((m) => (
                      <tr key={m.model} style={{ borderTop: '1px solid var(--border)' }}>
                        <td className="px-3 py-1.5" style={{ color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>{m.model}</td>
                        <td className="px-3 py-1.5" style={{ color: 'var(--text-muted)' }}>{m.size}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Action buttons */}
          <div className="flex items-center gap-2 pt-2" style={{ borderTop: '1px solid var(--border)' }}>
            <button
              onClick={onTest}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium transition-all duration-150"
              style={{
                border: '1px solid var(--border)',
                color: 'var(--text-secondary)',
                backgroundColor: 'var(--bg-primary)',
              }}
              onMouseEnter={(e) => {
                e.currentTarget.style.borderColor = 'var(--accent-dim)'
                e.currentTarget.style.color = 'var(--accent)'
              }}
              onMouseLeave={(e) => {
                e.currentTarget.style.borderColor = 'var(--border)'
                e.currentTarget.style.color = 'var(--text-secondary)'
              }}
            >
              {testResult === 'testing' ? (
                <Loader2 size={12} className="animate-spin" />
              ) : (
                <TestTube size={12} />
              )}
              {t('whisper_tab.test')}
            </button>

            {backend.config_fields.length > 0 && (
              <button
                onClick={handleSave}
                disabled={saveConfigMut.isPending}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded text-xs font-medium text-white"
                style={{ backgroundColor: 'var(--accent)' }}
              >
                {saveConfigMut.isPending ? (
                  <Loader2 size={12} className="animate-spin" />
                ) : (
                  <Save size={12} />
                )}
                {t('whisper_tab.save')}
              </button>
            )}

            {/* Test result inline */}
            {testResult && testResult !== 'testing' && (
              <span className="text-xs" style={{ color: testResult.healthy ? 'var(--success)' : 'var(--error)' }}>
                {testResult.healthy ? t('whisper_tab.healthy') : t('whisper_tab.error')}: {testResult.message}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

export function WhisperTab() {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const { data: backendsData, isLoading: backendsLoading } = useWhisperBackends()
  const { data: statsData } = useWhisperStats()
  const { data: whisperConfig, isLoading: configLoading } = useWhisperConfig()
  const saveConfigMut = useSaveWhisperConfig()
  const testBackendMut = useTestWhisperBackend()

  const [testResults, setTestResults] = useState<Record<string, WhisperHealthResult | 'testing'>>({})
  // Keep the user's edits across background refreshes without overwriting
  // unrelated settings when the form is saved.
  const [changes, setChanges] = useState<Partial<WhisperConfig>>({})
  const backends: WhisperBackendInfo[] = backendsData?.backends ?? []
  const stats: WhisperStats | undefined = statsData
  const local: WhisperConfig = { ...whisperConfig, ...changes }
  const enabled = !!local.whisper_enabled
  const selected = backends.find(b => b.name === local.whisper_backend)
  const backendChanged = local.whisper_backend !== whisperConfig?.whisper_backend
  const automatic = enabled && !!selected && !backendChanged && !!local.whisper_auto_fallback
  const score = automatic ? local.whisper_fallback_min_score : whisperConfig?.whisper_fallback_min_score
  const concurrency = local.max_concurrent_whisper
  const validScore = Number.isInteger(score) && score >= 0 && score <= 100
  const validConcurrency = Number.isInteger(concurrency) && concurrency >= 1 && concurrency <= 16
  const dirty = Object.entries(changes).some(([key, value]) => value !== whisperConfig?.[key])
  const canSave = dirty && (!enabled || !!selected) && validConcurrency && validScore

  function handleSaveConfig() {
    if (!canSave) return
    const update = { ...changes }
    if (!automatic) delete update.whisper_fallback_min_score
    saveConfigMut.mutate(update, {
      onSuccess: () => {
        setChanges({})
        toast(t('whisper_tab.config_saved'))
      },
      onError: () => toast(t('whisper_tab.config_save_failed'), 'error'),
    })
  }

  const handleTest = (name: string) => {
    setTestResults((prev) => ({ ...prev, [name]: 'testing' }))
    testBackendMut.mutate(name, {
      onSuccess: (result: WhisperHealthResult) => {
        setTestResults((prev) => ({ ...prev, [name]: result }))
        if (result.healthy) {
          toast(t('whisper_tab.backend_healthy', { name }))
        } else {
          toast(`${name}: ${result.message}`, 'error')
        }
      },
      onError: () => {
        setTestResults((prev) => ({ ...prev, [name]: { healthy: false, message: t('whisper_tab.test_request_failed') } }))
        toast(t('whisper_tab.backend_test_failed', { name }), 'error')
      },
    })
  }

  if (backendsLoading || configLoading) {
    return (
      <div className="flex items-center justify-center h-32">
        <Loader2 size={20} className="animate-spin" style={{ color: 'var(--accent)' }} />
      </div>
    )
  }

  if (!whisperConfig || !backendsData) {
    return <p role="alert" className="text-sm text-error">{t('whisper_tab.load_failed')}</p>
  }

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-border bg-surface p-5">
        <h3 className="text-sm font-semibold text-foreground">{t('whisper_tab.config_heading')}</h3>
        <fieldset disabled={saveConfigMut.isPending} className="min-w-0">
          <SettingRow label={t('whisper_tab.enable_whisper')} description={t('whisper_tab.enable_desc')}>
            <Toggle checked={enabled} onChange={value => setChanges(prev => ({
              ...prev, whisper_enabled: value, whisper_auto_fallback: false,
            }))} />
          </SettingRow>
          <SettingRow label={t('whisper_tab.active_backend')} description={t('whisper_tab.backend_desc')}>
            <div className="w-full space-y-2">
              <select
                aria-label={t('whisper_tab.active_backend')}
                value={selected?.name ?? ''}
                onChange={event => {
                  const name = event.target.value
                  setChanges(prev => ({ ...prev, whisper_backend: name, whisper_auto_fallback: false }))
                }}
                className="w-full rounded border border-border bg-page px-2.5 py-1.5 text-xs text-foreground"
              >
                <option value="" disabled>{tc('ui.select_backend')}</option>
                {backends.map(b => <option key={b.name} value={b.name}>{b.display_name}</option>)}
              </select>
              {selected && (
                <p className={selected.name === 'faster_whisper' ? 'text-xs text-muted' : 'text-xs text-warning'}>
                  {t(selected.name === 'faster_whisper' ? 'whisper_tab.audio_local' : 'whisper_tab.audio_remote',
                    { backend: selected.display_name })}
                </p>
              )}
            </div>
          </SettingRow>
          <SettingRow label={t('whisper_tab.max_concurrent_jobs')} description={t('whisper_tab.max_concurrent_desc')}>
            <input
              type="number" min={1} max={16} aria-invalid={!validConcurrency}
              value={Number.isNaN(concurrency) ? '' : concurrency}
              onChange={event => {
                const value = event.target.valueAsNumber
                setChanges(prev => ({ ...prev, max_concurrent_whisper: value }))
              }}
              className="w-24 rounded border border-border bg-page px-2.5 py-1.5 font-mono text-xs aria-invalid:border-error"
            />
          </SettingRow>
          <SettingRow
            className="border-t border-border"
            label={t('whisper_tab.auto_fallback')}
            description={t('whisper_tab.auto_fallback_desc')}
            helpText={t('whisper_tab.auto_fallback_help')}
          >
            <div className="flex items-start gap-3">
              <Toggle
                label={t('whisper_tab.auto_fallback')}
                checked={automatic}
                disabled={!enabled || !selected || backendChanged}
                onChange={value => setChanges(prev => ({ ...prev, whisper_auto_fallback: value }))}
              />
              <p className="text-xs leading-relaxed text-secondary">
                {t(backendChanged && enabled ? 'whisper_tab.save_backend_first'
                  : automatic ? 'whisper_tab.fallback_active' : 'whisper_tab.fallback_off')}
              </p>
            </div>
          </SettingRow>
          <SettingRow label={t('whisper_tab.fallback_min_score')} description={t('whisper_tab.fallback_min_score_desc')}>
            <input
              type="number" min={0} max={100} disabled={!automatic} aria-invalid={!validScore}
              value={Number.isNaN(score) ? '' : score}
              onChange={event => {
                const value = event.target.valueAsNumber
                setChanges(prev => ({ ...prev, whisper_fallback_min_score: value }))
              }}
              className="w-24 rounded border border-border bg-page px-2.5 py-1.5 font-mono text-xs aria-invalid:border-error disabled:opacity-50"
            />
          </SettingRow>
          <button
            onClick={handleSaveConfig}
            disabled={!canSave || saveConfigMut.isPending}
            className="flex items-center gap-1.5 rounded bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50"
          >
            {saveConfigMut.isPending ? <Loader2 size={12} className="animate-spin" /> : <Save size={12} />}
            {t('whisper_tab.save_config')}
          </button>
        </fieldset>

        {/* Stats summary */}
        {stats && stats.total > 0 && (
          <div className="pt-3 space-y-1" style={{ borderTop: '1px solid var(--border)' }}>
            <div className="flex items-center gap-2">
              <Activity size={12} style={{ color: 'var(--text-muted)' }} />
              <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
                {t('whisper_tab.statistics')}
              </span>
            </div>
            <div className="flex items-center gap-3 flex-wrap text-xs" style={{ color: 'var(--text-muted)' }}>
              <span>{t('whisper_tab.total_jobs', { count: stats.total })}</span>
              {stats.avg_processing_time > 0 && (
                <span>{t('whisper_tab.avg_processing', { seconds: Math.round(stats.avg_processing_time / 1000) })}</span>
              )}
              {Object.entries(stats.by_status).map(([status, count]) => (
                <span key={status}>{count} {status}</span>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Backend cards */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium" style={{ color: 'var(--text-secondary)' }}>
            {t('whisper_tab.backends_available', { count: backends.length })}
          </span>
        </div>

        {backends.length > 0 && !backends.some(backend => backend.name === 'faster_whisper') && (
          <p className="text-xs text-muted">{t('whisper_tab.local_missing')}</p>
        )}
        {backends.map((backend) => (
          <WhisperBackendCard
            key={backend.name}
            backend={backend}
            onTest={() => handleTest(backend.name)}
            testResult={testResults[backend.name]}
          />
        ))}

        {backends.length === 0 && (
          <div className="text-center py-8 text-sm" style={{ color: 'var(--text-muted)' }}>
            {t('whisper_tab.no_backends')}
          </div>
        )}
      </div>
    </div>
  )
}
