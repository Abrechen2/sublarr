import { api } from '@/api/core'

export type Consent = 'unset' | 'granted' | 'denied'

export async function getUsageStatsConsent(): Promise<{ consent: Consent }> {
  const { data } = await api.get('/usage-stats/consent')
  return data
}

export async function setUsageStatsConsent(
  consent: 'granted' | 'denied',
): Promise<{ consent: Consent }> {
  const { data } = await api.post('/usage-stats/consent', { consent })
  return data
}

export interface UsageStatsLastPayload {
  consent: Consent
  install_id: string
  endpoint_configured: boolean
  last_payload: Record<string, unknown> | null
  sent_at: string | null
}

export async function getUsageStatsLastPayload(): Promise<UsageStatsLastPayload> {
  const { data } = await api.get('/usage-stats/last-payload')
  return data
}
