import { api } from './core'
import { takeAck } from '@/lib/riskAck'
import type {
  AppConfig, LanguageProfile, HookConfig, WebhookConfig,
  MediaServerType, MediaServerInstance, MediaServerTestResult, MediaServerHealthResult,
  AuthStatus,
} from '@/lib/types'
import { withBase } from '@/basePath'

// ─── Config ──────────────────────────────────────────────────────────────────

export async function getConfig(): Promise<AppConfig> {
  const { data } = await api.get('/config')
  return data
}

export async function updateConfig(values: Record<string, unknown>) {
  const body = takeAck(values) ? { ...values, acknowledge_risk: true } : values
  const { data } = await api.put('/config', body)
  return data
}

// ─── Config Export/Import ────────────────────────────────────────────────────

export async function exportConfig(): Promise<AppConfig> {
  const { data } = await api.get('/config/export')
  return data
}

export interface ConfigImportResult {
  status: string
  imported_keys: string[]
  skipped_secrets: string[]
  /** Keys the server refused, with the reason (same rules as PUT /config). */
  skipped_invalid: { key: string; error: string }[]
}

export async function importConfig(config: Record<string, unknown>): Promise<ConfigImportResult> {
  const { data } = await api.post('/config/import', config)
  return data
}

// ─── Language Profiles ───────────────────────────────────────────────────────

export async function getLanguageProfiles(): Promise<LanguageProfile[]> {
  const { data } = await api.get('/language-profiles')
  return data.profiles
}

export async function createLanguageProfile(profile: Omit<LanguageProfile, 'id' | 'is_default'>): Promise<LanguageProfile> {
  const { data } = await api.post('/language-profiles', profile)
  return data
}

export async function updateLanguageProfile(id: number, profile: Partial<LanguageProfile>): Promise<LanguageProfile> {
  const { data } = await api.put(`/language-profiles/${id}`, profile)
  return data
}

export async function deleteLanguageProfile(id: number): Promise<void> {
  await api.delete(`/language-profiles/${id}`)
}

export async function assignProfile(
  type: 'series' | 'movie',
  arrId: number,
  profileId: number,
  instance?: string | null,
): Promise<void> {
  await api.put('/language-profiles/assign', {
    type,
    arr_id: arrId,
    profile_id: profileId,
    ...(instance ? { instance } : {}),
  })
}

export async function bulkAssignProfile(
  type: 'series' | 'movie',
  arrIds: number[],
  profileId: number,
  instance?: string | null,
): Promise<{ assigned: number; failed: Array<{ arr_id: number; error: string }> }> {
  const { data } = await api.put('/language-profiles/assign-bulk', {
    type,
    arr_ids: arrIds,
    profile_id: profileId,
    ...(instance ? { instance } : {}),
  })
  return data
}

export async function setProfileAsDefaultForAll(id: number): Promise<LanguageProfile> {
  const { data } = await api.post(`/language-profiles/${id}/set-as-default-for-all`)
  return data.profile
}

// ─── Events & Hooks ──────────────────────────────────────────────────────

export const getEventCatalog = () => api.get('/events/catalog').then(r => r.data)
export const getHookConfigs = (eventName?: string) => api.get('/hooks', { params: eventName ? { event_name: eventName } : {} }).then(r => r.data)
export const createHookConfig = (data: Partial<HookConfig>) => api.post('/hooks', data).then(r => r.data)
export const updateHookConfig = (id: number, data: Partial<HookConfig>) => api.put(`/hooks/${id}`, data).then(r => r.data)
export const deleteHookConfig = (id: number) => api.delete(`/hooks/${id}`)
export const testHook = (id: number) => api.post(`/hooks/${id}/test`).then(r => r.data)
export const getWebhookConfigs = (eventName?: string) => api.get('/webhooks', { params: eventName ? { event_name: eventName } : {} }).then(r => r.data)
export const createWebhookConfig = (data: Partial<WebhookConfig>) => api.post('/webhooks', data).then(r => r.data)
export const updateWebhookConfig = (id: number, data: Partial<WebhookConfig>) => api.put(`/webhooks/${id}`, data).then(r => r.data)
export const deleteWebhookConfig = (id: number) => api.delete(`/webhooks/${id}`)
export const testWebhook = (id: number) => api.post(`/webhooks/${id}/test`).then(r => r.data)
export const getHookLogs = (params?: { hook_id?: number; webhook_id?: number; limit?: number }) => api.get('/hooks/logs', { params }).then(r => r.data)
export const clearHookLogs = () => api.delete('/hooks/logs')
export const getScoringWeights = () => api.get('/scoring/weights').then(r => r.data)
export const updateScoringWeights = (data: { episode?: Record<string, number>; movie?: Record<string, number> }) => api.put('/scoring/weights', data).then(r => r.data)
export const resetScoringWeights = () => api.delete('/scoring/weights')
export const getProviderModifiers = () => api.get('/scoring/modifiers').then(r => r.data)
export const updateProviderModifiers = (data: Record<string, number>) => api.put('/scoring/modifiers', data).then(r => r.data)
export const deleteProviderModifier = (name: string) => api.delete(`/scoring/modifiers/${name}`)
export const getScoringPresets = () => api.get('/scoring/presets').then(r => r.data)
export const getScoringPreset = (name: string) => api.get(`/scoring/presets/${encodeURIComponent(name)}`).then(r => r.data)
export const importScoringPreset = (data: Record<string, unknown>) => api.post('/scoring/presets/import', data).then(r => r.data)

// ─── Penalty rules (Plan B4) ────────────────────────────────────────────────

export interface PenaltyRule {
  rule_id: string
  label: string
  description: string
  default_weight: number
  current_weight: number
}

export const getPenaltyRules = (): Promise<{ rules: PenaltyRule[] }> =>
  api.get('/scoring/penalty-rules').then(r => r.data)

export const updatePenaltyRule = (rule_id: string, weight: number): Promise<{ rule_id: string; weight: number }> =>
  api.put(`/scoring/penalty-rules/${encodeURIComponent(rule_id)}`, { weight }).then(r => r.data)

// ─── Release-group tiers ────────────────────────────────────────────────────

export interface ReleaseGroupTiers {
  tiers: string[]
  step: number
}

export const getReleaseGroupTiers = (): Promise<ReleaseGroupTiers> =>
  api.get('/scoring/release-group-tiers').then(r => r.data)

export const updateReleaseGroupTiers = (data: ReleaseGroupTiers): Promise<ReleaseGroupTiers> =>
  api.put('/scoring/release-group-tiers', data).then(r => r.data)

// ─── Custom regex scoring rules ─────────────────────────────────────────────

export interface CustomScoringRule {
  id: number
  name: string
  pattern: string
  weight: number
  enabled: boolean
}

export type CustomScoringRuleInput = Omit<CustomScoringRule, 'id'>

export const getCustomScoringRules = (): Promise<{ rules: CustomScoringRule[] }> =>
  api.get('/scoring/custom-rules').then(r => r.data)

export const createCustomScoringRule = (data: CustomScoringRuleInput): Promise<CustomScoringRule> =>
  api.post('/scoring/custom-rules', data).then(r => r.data)

export const updateCustomScoringRule = (id: number, data: CustomScoringRuleInput): Promise<CustomScoringRule> =>
  api.put(`/scoring/custom-rules/${id}`, data).then(r => r.data)

export const deleteCustomScoringRule = (id: number): Promise<{ id: number; deleted: boolean }> =>
  api.delete(`/scoring/custom-rules/${id}`).then(r => r.data)

// ─── Media Servers ──────────────────────────────────────────────────────────

export async function getMediaServerTypes(): Promise<MediaServerType[]> {
  const { data } = await api.get('/mediaservers/types')
  return data
}

export async function getMediaServerInstances(): Promise<MediaServerInstance[]> {
  const { data } = await api.get('/mediaservers/instances')
  return data
}

export async function saveMediaServerInstances(instances: MediaServerInstance[]): Promise<MediaServerInstance[]> {
  const { data } = await api.put('/mediaservers/instances', instances)
  return data
}

export async function testMediaServer(config: Record<string, unknown>): Promise<MediaServerTestResult> {
  const { data } = await api.post('/mediaservers/test', config)
  return data
}

export async function getMediaServerHealth(): Promise<MediaServerHealthResult[]> {
  const { data } = await api.get('/mediaservers/health')
  return data
}

// ─── Instances (Multi-Library) ────────────────────────────────────────────────

export interface InstanceConfig {
  name: string
  url: string
  api_key: string
  path_mapping?: string
}

export async function getSonarrInstances(): Promise<InstanceConfig[]> {
  const { data } = await api.get('/sonarr/instances')
  return data
}

export async function getRadarrInstances(): Promise<InstanceConfig[]> {
  const { data } = await api.get('/radarr/instances')
  return data
}

export async function testSonarrInstance(config: { url: string; api_key: string }): Promise<{ healthy: boolean; message: string }> {
  const { data } = await api.post('/sonarr/instances/test', config)
  return data
}

export async function testRadarrInstance(config: { url: string; api_key: string }): Promise<{ healthy: boolean; message: string }> {
  const { data } = await api.post('/radarr/instances/test', config)
  return data
}

// ─── Onboarding ──────────────────────────────────────────────────────────────

export async function getOnboardingStatus(): Promise<{
  completed: boolean
  has_sonarr: boolean
  has_radarr: boolean
  has_ollama: boolean
  has_providers: boolean
}> {
  const { data } = await api.get('/onboarding/status')
  return data
}

export async function completeOnboarding(): Promise<{ status: string }> {
  const { data } = await api.post('/onboarding/complete')
  return data
}

// ─── API Key Management ──────────────────────────────────────────────────────

export async function getApiKeys(): Promise<{ services: import('@/lib/types').ApiKeyService[] }> {
  const { data } = await api.get('/api-keys')
  return data
}

export async function getApiKeyService(service: string): Promise<import('@/lib/types').ApiKeyService> {
  const { data } = await api.get(`/api-keys/${service}`)
  return data
}

export async function updateApiKey(service: string, keyName: string, value: string): Promise<{ status: string }> {
  const { data } = await api.put(`/api-keys/${service}`, { [keyName]: value })
  return data
}

export async function testApiKey(service: string): Promise<{ success: boolean; message: string }> {
  const { data } = await api.post(`/api-keys/${service}/test`)
  return data
}

export async function exportApiKeys(): Promise<Blob> {
  const { data } = await api.post('/api-keys/export', {}, { responseType: 'blob' })
  return data
}

export async function importApiKeys(file: File): Promise<{ status: string; imported: number; skipped: number }> {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await api.post('/api-keys/import', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

function bazarrForm(files: File[], confirm: boolean): FormData {
  const formData = new FormData()
  for (const file of files) formData.append('file', file)
  if (confirm) formData.append('confirm', 'true')
  return formData
}

/** Read Bazarr files (config.yaml/.ini, bazarr.db, or a ZIP) and preview the import. */
export async function importBazarrConfig(files: File[]): Promise<import('@/lib/types').BazarrMigrationPreview> {
  const { data } = await api.post('/api-keys/import/bazarr', bazarrForm(files, false), {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

/**
 * Apply the import. The preview masks every secret, so the files themselves
 * are sent again — the server re-reads them rather than trusting a preview.
 */
export async function confirmBazarrImport(files: File[]): Promise<import('@/lib/types').BazarrMigrationResult> {
  const { data } = await api.post('/api-keys/import/bazarr', bazarrForm(files, true), {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

// ─── UI Auth ─────────────────────────────────────────────────────────────────

export interface WebhookSecret {
  webhook_secret: string
  legacy_auth: boolean
}

export async function getWebhookSecret(): Promise<WebhookSecret> {
  const { data } = await api.get('/system/webhook-secret')
  return data
}

export async function regenerateWebhookSecret(): Promise<{ webhook_secret: string }> {
  const { data } = await api.post('/system/webhook-secret/regenerate')
  return data
}

export async function getAuthStatus(): Promise<AuthStatus> {
  const { data } = await api.get('/auth/status')
  return data
}

export async function setupAuth(
  body: ({ action: 'set_password'; password: string } | { action: 'disable' }) & { setup_token?: string },
): Promise<void> {
  await api.post('/auth/setup', body)
}

export async function login(password: string): Promise<void> {
  await api.post('/auth/login', { password })
}

export async function logout(): Promise<void> {
  await api.post('/auth/logout')
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  await api.post('/auth/change-password', { current_password: currentPassword, new_password: newPassword })
}

/** Switching on takes a new password; switching off takes the current one and deletes it. */
export async function toggleAuth(enabled: boolean, password: string): Promise<void> {
  await api.post('/auth/toggle', enabled ? { enabled, new_password: password } : { enabled, password })
}

/** Fetch the streaming_enabled flag from config. */
export async function getStreamingEnabled(): Promise<boolean> {
  const { data } = await api.get<{ streaming_enabled?: boolean }>('/config')
  return data.streaming_enabled ?? true
}

/** Mint a short-lived, path-scoped stream token for a media file.
 *  The token (not the API key) is what goes in the <video> URL, so the raw
 *  key never lands in web-server access logs. */
export async function createStreamToken(filePath: string): Promise<string> {
  const { data } = await api.post<{ token: string; expires_at: number }>(
    '/media/stream-token',
    { path: filePath },
  )
  return data.token
}

/** Build a browser-native stream URL from a path + token. The token authorises
 *  this single path for a few hours; the API key is never embedded in the URL. */
export function buildStreamUrl(filePath: string, token: string): string {
  const encoded = encodeURIComponent(filePath)
  return withBase(`/api/v1/media/stream?path=${encoded}&token=${encodeURIComponent(token)}`)
}

/** Fetch raw subtitle/media text through the authenticated axios instance so
 *  the X-Api-Key travels in a header, not the URL. Used for subtitle loads
 *  where fetch()-with-headers is possible (unlike a <video> src). */
/** Text of the ``subIndex``-th subtitle track inside a video (ASS or SRT). */
export async function fetchEmbeddedSubtitle(
  videoPath: string,
  subIndex: number,
  signal?: AbortSignal,
): Promise<string> {
  const { data } = await api.get<string>('/video/embedded-subtitle', {
    params: { file_path: videoPath, sub_index: subIndex },
    responseType: 'text',
    transformResponse: (raw) => raw,
    signal,
  })
  return data
}

export async function fetchMediaText(filePath: string, signal?: AbortSignal): Promise<string> {
  const { data } = await api.get<string>('/media/stream', {
    params: { path: filePath },
    responseType: 'text',
    transformResponse: (raw) => raw,
    signal,
  })
  return data
}
