import { api } from './core'
import { instanceParams } from './library'
import type { EpisodeHealthResult, HealthFixResult, HealthReport } from '@/types/subtitleHealth'

// Ids repeat across Sonarr instances: calls name the instance the id belongs to (#69).
export async function scanEpisodeHealth(
  epId: number,
  instance?: string | null,
): Promise<EpisodeHealthResult> {
  const { data } = await api.post(`/library/episodes/${epId}/health/scan`, undefined, {
    params: instanceParams(instance),
  })
  return data
}

export async function scanSeriesHealth(
  seriesId: number,
  instance?: string | null,
): Promise<{ status: string; series_id: number }> {
  const { data } = await api.post(`/library/series/${seriesId}/health/scan`, undefined, {
    params: instanceParams(instance),
  })
  return data
}

export async function fixHealthIssue(
  epId: number,
  findingId: number,
  action: string,
  opts?: Record<string, unknown>,
  instance?: string | null,
): Promise<HealthFixResult> {
  const { data } = await api.post(
    `/library/episodes/${epId}/health/fix`,
    { finding_id: findingId, action, opts },
    { params: instanceParams(instance) },
  )
  return data
}

export async function rollbackHealthFix(
  fixId: number,
): Promise<{ restored: boolean; reason?: string }> {
  const { data } = await api.post(`/subtitle-health/fixes/${fixId}/rollback`)
  return data
}

export async function dismissHealthFinding(findingId: number): Promise<{ dismissed: boolean }> {
  const { data } = await api.post(`/subtitle-health/findings/${findingId}/dismiss`)
  return data
}

export async function getHealthReport(): Promise<HealthReport> {
  const { data } = await api.get('/subtitle-health/report')
  return data
}
