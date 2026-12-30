/**
 * EventsHooksTabContent — Events browser, Shell Hooks, Outgoing Webhooks, Execution Log.
 *
 * Extracted from EventsTab.tsx (pure file split, no functional changes).
 * Import as `EventsHooksTab` for backwards compatibility via EventsTab.tsx barrel.
 */
import { serverText } from '@/lib/serverText'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  useEventCatalog, useHookConfigs, useCreateHook, useUpdateHook, useDeleteHook, useTestHook,
  useWebhookConfigs, useCreateWebhook, useUpdateWebhook, useDeleteWebhook, useTestWebhook,
  useHookLogs, useClearHookLogs,
} from '@/hooks/useApi'
import { Loader2, TestTube, ChevronUp, ChevronDown, Trash2, Plus, Edit2, X, Check, Eye, EyeOff, CheckCircle, XCircle } from 'lucide-react'
import { toast } from '@/components/shared/Toast'
import { Toggle } from '@/components/shared/Toggle'
import type { EventCatalogItem, HookConfig, WebhookConfig, HookLog } from '@/lib/types'

// ─── Events & Hooks Tab ──────────────────────────────────────────────────────

export function EventsHooksTab() {
  const { t } = useTranslation('settings')
  const { data: eventCatalog } = useEventCatalog()
  const { data: hooks } = useHookConfigs()
  const { data: webhooks } = useWebhookConfigs()
  const { data: logs } = useHookLogs()
  const createHook = useCreateHook()
  const updateHook = useUpdateHook()
  const deleteHook = useDeleteHook()
  const testHookMut = useTestHook()
  const createWebhook = useCreateWebhook()
  const updateWebhook = useUpdateWebhook()
  const deleteWebhook = useDeleteWebhook()
  const testWebhookMut = useTestWebhook()
  const clearLogs = useClearHookLogs()

  const [hooksOpen, setHooksOpen] = useState(true)
  const [webhooksOpen, setWebhooksOpen] = useState(true)
  const [logsOpen, setLogsOpen] = useState(false)

  // Hook add/edit form
  const [hookForm, setHookForm] = useState<{ name: string; event_name: string; script_path: string; timeout_seconds: number } | null>(null)
  const [editingHookId, setEditingHookId] = useState<number | null>(null)

  // Webhook add/edit form
  const [webhookForm, setWebhookForm] = useState<{ name: string; event_name: string; url: string; secret: string; retry_count: number; timeout_seconds: number } | null>(null)
  const [editingWebhookId, setEditingWebhookId] = useState<number | null>(null)
  const [showWebhookSecret, setShowWebhookSecret] = useState(false)

  // Expanded log rows
  const [expandedLog, setExpandedLog] = useState<number | null>(null)

  const events: EventCatalogItem[] = eventCatalog || []
  const hookList: HookConfig[] = hooks || []
  const webhookList: WebhookConfig[] = webhooks || []
  const logList: HookLog[] = logs || []

  const handleCreateHook = () => {
    if (!hookForm) return
    if (editingHookId !== null) {
      updateHook.mutate({ id: editingHookId, data: hookForm }, {
        onSuccess: () => { setHookForm(null); setEditingHookId(null); toast(t('events_hooks_page.toast_hook_updated')) },
        onError: () => toast(t('events_hooks_page.toast_hook_update_failed'), 'error'),
      })
    } else {
      createHook.mutate(hookForm, {
        onSuccess: () => { setHookForm(null); toast(t('events_hooks_page.toast_hook_created')) },
        onError: () => toast(t('events_hooks_page.toast_hook_create_failed'), 'error'),
      })
    }
  }

  const handleCreateWebhook = () => {
    if (!webhookForm) return
    if (editingWebhookId !== null) {
      updateWebhook.mutate({ id: editingWebhookId, data: webhookForm }, {
        onSuccess: () => { setWebhookForm(null); setEditingWebhookId(null); toast(t('events_hooks_page.toast_webhook_updated')) },
        onError: () => toast(t('events_hooks_page.toast_webhook_update_failed'), 'error'),
      })
    } else {
      createWebhook.mutate(webhookForm, {
        onSuccess: () => { setWebhookForm(null); toast(t('events_hooks_page.toast_webhook_created')) },
        onError: () => toast(t('events_hooks_page.toast_webhook_create_failed'), 'error'),
      })
    }
  }

  return (
    <div className="space-y-4">
      {/* Shell Hooks Section */}
      <div className="rounded-lg overflow-hidden" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}>
        <button
          onClick={() => setHooksOpen(!hooksOpen)}
          className="w-full flex items-center justify-between px-4 py-3 text-left"
        >
          <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>{t('hooks.shell_hooks')}</span>
          {hooksOpen ? <ChevronUp size={16} style={{ color: 'var(--text-muted)' }} /> : <ChevronDown size={16} style={{ color: 'var(--text-muted)' }} />}
        </button>
        {hooksOpen && (
          <div className="px-4 pb-4 space-y-3" style={{ borderTop: '1px solid var(--border)' }}>
            {hookList.map((hook) => (
              <div key={hook.id} className="rounded-md p-3 space-y-2" style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)' }}>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{hook.name}</span>
                    <span className="px-1.5 py-0.5 rounded text-[10px] font-medium" style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}>
                      {hook.event_name}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    <Toggle
                      label={`${t('hooks.shell_hooks')} · ${hook.name}`}
                      checked={hook.enabled}
                      onChange={() => updateHook.mutate({ id: hook.id, data: { enabled: !hook.enabled } })}
                    />
                    <button
                      aria-label={`${t('common:actions.edit')} · ${hook.name}`}
                      onClick={() => { setEditingHookId(hook.id); setHookForm({ name: hook.name, event_name: hook.event_name, script_path: hook.script_path, timeout_seconds: hook.timeout_seconds }) }}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--text-muted)' }}
                    ><Edit2 size={13} /></button>
                    <button
                      aria-label={`${t('common:actions.test')} · ${hook.name}`}
                      onClick={() => testHookMut.mutate(hook.id, {
                        onSuccess: (r) => toast(r.success ? t('events_hooks_page.toast_test_passed', { code: r.exit_code }) : t('events_hooks_page.toast_test_failed', { error: r.stderr || r.error }), r.success ? 'success' : 'error'),
                        onError: () => toast(t('events_hooks_page.toast_test_failed_generic'), 'error'),
                      })}
                      disabled={testHookMut.isPending}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--accent)' }}
                    >{testHookMut.isPending ? <Loader2 size={13} className="animate-spin" /> : <TestTube size={13} />}</button>
                    <button
                      aria-label={`${t('common:actions.delete')} · ${hook.name}`}
                      onClick={() => { if (confirm(t('events_hooks_page.confirm_delete_hook'))) deleteHook.mutate(hook.id) }}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--error)' }}
                    ><Trash2 size={13} /></button>
                  </div>
                </div>
                <div className="flex items-center gap-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>{hook.script_path}</span>
                  {hook.trigger_count > 0 && <span>{t('events_hooks_page.triggers_count', { count: hook.trigger_count })}</span>}
                  {hook.last_triggered_at && <span>{t('events_hooks_page.last_triggered', { time: new Date(hook.last_triggered_at).toLocaleString() })}</span>}
                </div>
              </div>
            ))}

            {/* Hook form */}
            {hookForm ? (
              <div className="rounded-md p-3 space-y-2" style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--accent-dim)' }}>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    aria-label={t('events_hooks_page.hook_name')}
                    value={hookForm.name} onChange={(e) => setHookForm({ ...hookForm, name: e.target.value })}
                    placeholder={t('events_hooks_page.hook_name')}
                    className="px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                  />
                  <select
                    aria-label={`${t('hooks.shell_hooks')} · ${t('events_hooks_page.select_event')}`}
                    value={hookForm.event_name} onChange={(e) => setHookForm({ ...hookForm, event_name: e.target.value })}
                    className="px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                  >
                    <option value="">{t('events_hooks_page.select_event')}</option>
                    {events.map((ev) => <option key={ev.name} value={ev.name}>{serverText(ev.label)}</option>)}
                  </select>
                </div>
                <div className="grid grid-cols-[1fr_auto] gap-2">
                  <input
                    aria-label={t('system_hooks_page.form.script_path')}
                    value={hookForm.script_path} onChange={(e) => setHookForm({ ...hookForm, script_path: e.target.value })}
                    placeholder="/config/hooks/my-script.sh"
                    className="px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
                  />
                  <input
                    type="number" value={hookForm.timeout_seconds} onChange={(e) => setHookForm({ ...hookForm, timeout_seconds: parseInt(e.target.value) || 30 })}
                    className="w-20 px-2 py-1.5 rounded text-sm text-center" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                    title={t('events_hooks_page.timeout_seconds')}
                  />
                </div>
                <div className="flex items-center gap-2">
                  <button onClick={handleCreateHook} disabled={createHook.isPending || updateHook.isPending}
                    className="flex items-center gap-1 px-3 py-1.5 rounded text-xs font-medium text-white" style={{ backgroundColor: 'var(--accent)' }}>
                    <Check size={12} />{editingHookId ? t('events_hooks_page.update') : t('events_hooks_page.create')}
                  </button>
                  <button aria-label={`${t('common:actions.cancel')} · ${t('hooks.shell_hooks')}`} onClick={() => { setHookForm(null); setEditingHookId(null) }} className="px-3 py-1.5 rounded text-xs" style={{ color: 'var(--text-muted)' }}>
                    <X size={12} />
                  </button>
                </div>
              </div>
            ) : (
              <button
                onClick={() => setHookForm({ name: '', event_name: '', script_path: '', timeout_seconds: 30 })}
                className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-medium" style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)' }}
              ><Plus size={13} /> {t('events_hooks_page.add_hook')}</button>
            )}
          </div>
        )}
      </div>

      {/* Outgoing Webhooks Section */}
      <div className="rounded-lg overflow-hidden" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}>
        <button
          onClick={() => setWebhooksOpen(!webhooksOpen)}
          className="w-full flex items-center justify-between px-4 py-3 text-left"
        >
          <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>{t('hooks.outgoing_webhooks')}</span>
          {webhooksOpen ? <ChevronUp size={16} style={{ color: 'var(--text-muted)' }} /> : <ChevronDown size={16} style={{ color: 'var(--text-muted)' }} />}
        </button>
        {webhooksOpen && (
          <div className="px-4 pb-4 space-y-3" style={{ borderTop: '1px solid var(--border)' }}>
            {webhookList.map((wh) => (
              <div key={wh.id} className="rounded-md p-3 space-y-2" style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--border)' }}>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium" style={{ color: 'var(--text-primary)' }}>{wh.name}</span>
                    <span className="px-1.5 py-0.5 rounded text-[10px] font-medium" style={{ backgroundColor: 'var(--accent-bg)', color: 'var(--accent)' }}>
                      {wh.event_name === '*' ? t('hooks.all_events') : wh.event_name}
                    </span>
                    {wh.last_status_code > 0 && (
                      <span className="px-1.5 py-0.5 rounded text-[10px] font-medium" style={{
                        backgroundColor: wh.last_status_code >= 200 && wh.last_status_code < 300 ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.15)',
                        color: wh.last_status_code >= 200 && wh.last_status_code < 300 ? 'var(--success)' : 'var(--error)',
                      }}>
                        {wh.last_status_code}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <Toggle
                      label={`${t('hooks.outgoing_webhooks')} · ${wh.name}`}
                      checked={wh.enabled}
                      onChange={() => updateWebhook.mutate({ id: wh.id, data: { enabled: !wh.enabled } })}
                    />
                    <button
                      aria-label={`${t('common:actions.edit')} · ${wh.name}`}
                      onClick={() => { setEditingWebhookId(wh.id); setWebhookForm({ name: wh.name, event_name: wh.event_name, url: wh.url, secret: wh.secret, retry_count: wh.retry_count, timeout_seconds: wh.timeout_seconds }) }}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--text-muted)' }}
                    ><Edit2 size={13} /></button>
                    <button
                      aria-label={`${t('common:actions.test')} · ${wh.name}`}
                      onClick={() => testWebhookMut.mutate(wh.id, {
                        onSuccess: (r) => toast(r.success ? t('events_hooks_page.toast_webhook_ok', { code: r.status_code }) : t('events_hooks_page.toast_webhook_failed', { error: r.error || r.status_code }), r.success ? 'success' : 'error'),
                        onError: () => toast(t('events_hooks_page.toast_test_failed_generic'), 'error'),
                      })}
                      disabled={testWebhookMut.isPending}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--accent)' }}
                    >{testWebhookMut.isPending ? <Loader2 size={13} className="animate-spin" /> : <TestTube size={13} />}</button>
                    <button
                      aria-label={`${t('common:actions.delete')} · ${wh.name}`}
                      onClick={() => { if (confirm(t('events_hooks_page.confirm_delete_webhook'))) deleteWebhook.mutate(wh.id) }}
                      className="p-1 rounded hover:opacity-80" style={{ color: 'var(--error)' }}
                    ><Trash2 size={13} /></button>
                  </div>
                </div>
                <div className="flex items-center gap-3 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                  <span style={{ fontFamily: 'var(--font-mono)' }}>{wh.url.length > 50 ? wh.url.slice(0, 50) + '...' : wh.url}</span>
                  {wh.consecutive_failures > 0 && <span style={{ color: 'var(--error)' }}>{t('events_hooks_page.failures_count', { count: wh.consecutive_failures })}</span>}
                  {wh.trigger_count > 0 && <span>{t('events_hooks_page.triggers_count', { count: wh.trigger_count })}</span>}
                </div>
              </div>
            ))}

            {/* Webhook form */}
            {webhookForm ? (
              <div className="rounded-md p-3 space-y-2" style={{ backgroundColor: 'var(--bg-primary)', border: '1px solid var(--accent-dim)' }}>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    aria-label={t('events_hooks_page.webhook_name')}
                    value={webhookForm.name} onChange={(e) => setWebhookForm({ ...webhookForm, name: e.target.value })}
                    placeholder={t('events_hooks_page.webhook_name')}
                    className="px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                  />
                  <select
                    aria-label={`${t('hooks.outgoing_webhooks')} · ${t('events_hooks_page.select_event')}`}
                    value={webhookForm.event_name} onChange={(e) => setWebhookForm({ ...webhookForm, event_name: e.target.value })}
                    className="px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                  >
                    <option value="">{t('events_hooks_page.select_event')}</option>
                    <option value="*">{t('hooks.all_events')}</option>
                    {events.map((ev) => <option key={ev.name} value={ev.name}>{serverText(ev.label)}</option>)}
                  </select>
                </div>
                <input
                  aria-label={t('webhooks_page.webhook_url_label')}
                  value={webhookForm.url} onChange={(e) => setWebhookForm({ ...webhookForm, url: e.target.value })}
                  placeholder="https://example.com/webhook"
                  className="w-full px-2 py-1.5 rounded text-sm" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}
                />
                <div className="grid grid-cols-[1fr_auto_auto] gap-2">
                  <div className="relative">
                    <input
                      type={showWebhookSecret ? 'text' : 'password'}
                      aria-label={t('events_hooks_page.secret_hmac')}
                      value={webhookForm.secret} onChange={(e) => setWebhookForm({ ...webhookForm, secret: e.target.value })}
                      placeholder={t('events_hooks_page.secret_hmac')}
                      className="w-full px-2 py-1.5 rounded text-sm pr-8" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                    />
                    <button aria-label={t(showWebhookSecret ? 'webhooks_page.secret_hide' : 'webhooks_page.secret_show')} onClick={() => setShowWebhookSecret(!showWebhookSecret)} className="absolute right-2 top-1/2 -translate-y-1/2" style={{ color: 'var(--text-muted)' }}>
                      {showWebhookSecret ? <EyeOff size={13} /> : <Eye size={13} />}
                    </button>
                  </div>
                  <input
                    type="number" value={webhookForm.retry_count} onChange={(e) => setWebhookForm({ ...webhookForm, retry_count: parseInt(e.target.value) || 3 })}
                    className="w-16 px-2 py-1.5 rounded text-sm text-center" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                    title={t('events_hooks_page.retries')}
                  />
                  <input
                    type="number" value={webhookForm.timeout_seconds} onChange={(e) => setWebhookForm({ ...webhookForm, timeout_seconds: parseInt(e.target.value) || 10 })}
                    className="w-16 px-2 py-1.5 rounded text-sm text-center" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}
                    title={t('events_hooks_page.timeout_seconds')}
                  />
                </div>
                <div className="flex items-center gap-2">
                  <button onClick={handleCreateWebhook} disabled={createWebhook.isPending || updateWebhook.isPending}
                    className="flex items-center gap-1 px-3 py-1.5 rounded text-xs font-medium text-white" style={{ backgroundColor: 'var(--accent)' }}>
                    <Check size={12} />{editingWebhookId ? t('events_hooks_page.update') : t('events_hooks_page.create')}
                  </button>
                  <button aria-label={`${t('common:actions.cancel')} · ${t('hooks.outgoing_webhooks')}`} onClick={() => { setWebhookForm(null); setEditingWebhookId(null); setShowWebhookSecret(false) }} className="px-3 py-1.5 rounded text-xs" style={{ color: 'var(--text-muted)' }}>
                    <X size={12} />
                  </button>
                </div>
              </div>
            ) : (
              <button
                onClick={() => setWebhookForm({ name: '', event_name: '', url: '', secret: '', retry_count: 3, timeout_seconds: 10 })}
                className="flex items-center gap-1.5 px-3 py-2 rounded-md text-xs font-medium" style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)' }}
              ><Plus size={13} /> {t('events_hooks_page.add_webhook')}</button>
            )}
          </div>
        )}
      </div>

      {/* Execution Log Section */}
      <div className="rounded-lg overflow-hidden" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}>
        <button
          onClick={() => setLogsOpen(!logsOpen)}
          className="w-full flex items-center justify-between px-4 py-3 text-left"
        >
          <div className="flex items-center gap-2">
            <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>{t('hooks.execution_log')}</span>
            {logList.length > 0 && (
              <span className="px-1.5 py-0.5 rounded text-[10px] font-medium" style={{ backgroundColor: 'var(--bg-primary)', color: 'var(--text-muted)' }}>
                {logList.length}
              </span>
            )}
          </div>
          {logsOpen ? <ChevronUp size={16} style={{ color: 'var(--text-muted)' }} /> : <ChevronDown size={16} style={{ color: 'var(--text-muted)' }} />}
        </button>
        {logsOpen && (
          <div className="px-4 pb-4 space-y-3" style={{ borderTop: '1px solid var(--border)' }}>
            {logList.length > 0 && (
              <div className="flex justify-end pt-2">
                <button
                  onClick={() => { if (confirm(t('events_hooks_page.confirm_clear_logs'))) clearLogs.mutate(undefined, { onSuccess: () => toast(t('events_hooks_page.toast_logs_cleared')) }) }}
                  className="flex items-center gap-1 px-2 py-1 rounded text-[11px]" style={{ color: 'var(--error)' }}
                ><Trash2 size={11} /> {t('events_hooks_page.clear_logs')}</button>
              </div>
            )}
            <div className="overflow-x-auto">
              <table className="w-full text-[12px]">
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border)' }}>
                    <th className="text-left py-1.5 px-2 font-medium" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.col_time')}</th>
                    <th className="text-left py-1.5 px-2 font-medium" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.col_event')}</th>
                    <th className="text-left py-1.5 px-2 font-medium" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.col_type')}</th>
                    <th className="text-left py-1.5 px-2 font-medium" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.col_status')}</th>
                    <th className="text-right py-1.5 px-2 font-medium" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.col_duration')}</th>
                  </tr>
                </thead>
                <tbody>
                  {logList.map((log) => (
                    <>
                      <tr
                        key={log.id}
                        onClick={() => setExpandedLog(expandedLog === log.id ? null : log.id)}
                        className="cursor-pointer hover:opacity-80"
                        style={{ borderBottom: '1px solid var(--border)' }}
                      >
                        <td className="py-1.5 px-2" style={{ color: 'var(--text-secondary)' }}>{new Date(log.triggered_at).toLocaleString()}</td>
                        <td className="py-1.5 px-2" style={{ color: 'var(--text-primary)' }}>{log.event_name}</td>
                        <td className="py-1.5 px-2">
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-medium" style={{
                            backgroundColor: log.hook_type === 'script' ? 'rgba(139,92,246,0.15)' : 'rgba(59,130,246,0.15)',
                            color: log.hook_type === 'script' ? '#8b5cf6' : '#3b82f6',
                          }}>{log.hook_type}</span>
                        </td>
                        <td className="py-1.5 px-2">
                          {log.success ? <CheckCircle size={14} style={{ color: 'var(--success)' }} /> : <XCircle size={14} style={{ color: 'var(--error)' }} />}
                        </td>
                        <td className="py-1.5 px-2 text-right" style={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>{log.duration_ms}ms</td>
                      </tr>
                      {expandedLog === log.id && (
                        <tr key={`${log.id}-detail`}>
                          <td colSpan={5} className="px-2 py-2">
                            <div className="rounded p-2 text-[11px] space-y-1" style={{ backgroundColor: 'var(--bg-primary)', fontFamily: 'var(--font-mono)' }}>
                              {log.stdout && <div><span style={{ color: 'var(--text-muted)' }}>stdout:</span> <span style={{ color: 'var(--text-secondary)' }}>{log.stdout}</span></div>}
                              {log.stderr && <div><span style={{ color: 'var(--text-muted)' }}>stderr:</span> <span style={{ color: 'var(--error)' }}>{log.stderr}</span></div>}
                              {log.error && <div><span style={{ color: 'var(--text-muted)' }}>error:</span> <span style={{ color: 'var(--error)' }}>{log.error}</span></div>}
                              {log.exit_code !== null && <div><span style={{ color: 'var(--text-muted)' }}>exit_code:</span> {log.exit_code}</div>}
                              {log.status_code !== null && <div><span style={{ color: 'var(--text-muted)' }}>status_code:</span> {log.status_code}</div>}
                            </div>
                          </td>
                        </tr>
                      )}
                    </>
                  ))}
                </tbody>
              </table>
            </div>
            {logList.length === 0 && (
              <p className="text-center text-xs py-4" style={{ color: 'var(--text-muted)' }}>{t('events_hooks_page.no_execution_logs')}</p>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
