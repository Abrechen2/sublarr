import { api } from './core';
import type {
  LibraryInfo,
  SeriesDetail,
  MovieDetail,
  EpisodeHistoryEntry,
  WantedSearchResponse,
  SubtitleBackupListResponse,
  SubtitleBackupCleanupRequest,
  SubtitleBackupCleanupResponse,
} from '@/lib/types';
import { withBase } from '@/basePath';

// ─── Library ─────────────────────────────────────────────────────────────────

/** Which Sonarr/Radarr instance to list; none means the default (first) one. */
export interface LibraryInstanceSelection {
  sonarrInstance?: string | null;
  radarrInstance?: string | null;
}

export async function getLibrary(selection: LibraryInstanceSelection = {}, kind?: keyof LibraryInfo): Promise<LibraryInfo> {
  const params: Record<string, string> = {};
  if (kind) params.kind = kind;
  if (selection.sonarrInstance) params.sonarr_instance = selection.sonarrInstance;
  if (selection.radarrInstance) params.radarr_instance = selection.radarrInstance;
  const { data } = await api.get('/library', { params });
  return data;
}

/** The configured Sonarr/Radarr instances and their webhook paths (#69). */
export interface LibraryInstances {
  sonarr: string[];
  radarr: string[];
  default: { sonarr: string | null; radarr: string | null };
  webhook_urls: { sonarr: Record<string, string>; radarr: Record<string, string> };
}

export async function getLibraryInstances(): Promise<LibraryInstances> {
  const { data } = await api.get('/library/instances');
  return data;
}

/** Ids are only unique per Sonarr/Radarr instance: calls that address a series or
 *  movie send the instance it belongs to (none = the default instance). */
export function instanceParams(instance?: string | null): { instance: string } | undefined {
  return instance ? { instance } : undefined;
}

export async function getSeriesDetail(
  seriesId: number,
  instance?: string | null
): Promise<SeriesDetail> {
  const { data } = await api.get(`/library/series/${seriesId}`, {
    params: instanceParams(instance),
  });
  return data;
}

export async function getMovieDetail(
  movieId: number,
  instance?: string | null
): Promise<MovieDetail> {
  const { data } = await api.get(`/standalone/movies/${movieId}`, {
    params: instanceParams(instance),
  });
  return data;
}

// ─── Episode Search & History ─────────────────────────────────────────────────

/** Standalone episodes (no Sonarr) are keyed by their wanted-item id, or a
 *  negative synthetic id once fully subtitled — the backend then resolves the
 *  episode from its `file_path` (#226). Sonarr episodes pass no path. */
function episodeParams(
  filePath?: string,
  instance?: string | null
): { file_path?: string; instance?: string } | undefined {
  const params = {
    ...(filePath ? { file_path: filePath } : {}),
    ...(instance ? { instance } : {}),
  };
  return Object.keys(params).length ? params : undefined;
}

export async function episodeSearch(
  episodeId: number,
  filePath?: string,
  instance?: string | null
): Promise<WantedSearchResponse> {
  const { data } = await api.post(`/episodes/${episodeId}/search`, undefined, {
    params: episodeParams(filePath, instance),
  });
  return data;
}

export async function episodeHistory(
  episodeId: number,
  filePath?: string,
  instance?: string | null
): Promise<{ entries: EpisodeHistoryEntry[] }> {
  const { data } = await api.get(`/episodes/${episodeId}/history`, {
    params: episodeParams(filePath, instance),
  });
  return data;
}

// ─── Interactive Search ───────────────────────────────────────────────────────

export interface InteractiveSearchResult {
  provider_name: string;
  subtitle_id: string;
  language: string;
  format: string;
  filename: string;
  release_info: string;
  score: number;
  score_breakdown?: Record<string, number>;
  hearing_impaired: boolean;
  forced: boolean;
  /** full | forced | signs */
  kind?: string;
  matches: string[];
  machine_translated?: boolean;
  mt_confidence?: number; // 0-100
  uploader_trust_bonus?: number; // 0-20
  uploader_name?: string;
}

export interface InteractiveSearchResponse {
  results: InteractiveSearchResult[];
  total: number;
  item: { id: number; title: string; item_type: string };
}

export interface DownloadSpecificPayload {
  provider_name: string;
  subtitle_id: string;
  language: string;
  translate: boolean;
}

export interface DownloadSpecificResult {
  success: boolean;
  path?: string;
  format?: string;
  translated?: boolean;
  error?: string;
}

/** `allProviders` widens the search past the profile's provider list — the
 *  escape hatch for a profile too narrow to find anything (forgejo #18). */
export async function searchInteractive(
  itemId: number,
  allProviders = false
): Promise<InteractiveSearchResponse> {
  const { data } = await api.get(`/wanted/${itemId}/search-providers`, {
    params: allProviders ? { all_providers: true } : undefined,
  });
  return data;
}

export async function searchInteractiveEpisode(
  episodeId: number,
  allProviders = false,
  filePath?: string,
  instance?: string | null
): Promise<InteractiveSearchResponse> {
  const params = {
    ...(allProviders ? { all_providers: true } : {}),
    ...episodeParams(filePath, instance),
  };
  const { data } = await api.get(`/episodes/${episodeId}/search-providers`, {
    params: Object.keys(params).length ? params : undefined,
  });
  return data;
}

export async function downloadSpecific(
  itemId: number,
  payload: DownloadSpecificPayload
): Promise<DownloadSpecificResult> {
  const { data } = await api.post(`/wanted/${itemId}/download-specific`, payload);
  return data;
}

export async function downloadSpecificEpisode(
  episodeId: number,
  payload: DownloadSpecificPayload,
  filePath?: string,
  instance?: string | null
): Promise<DownloadSpecificResult> {
  const { data } = await api.post(`/episodes/${episodeId}/download-specific`, payload, {
    params: episodeParams(filePath, instance),
  });
  return data;
}

// ─── Combined / bilingual subtitles (V1.6 #1) ────────────────────────────────

export interface CombineSubtitlesPayload {
  languages: string[];
  format: 'ass' | 'srt';
  translate_missing?: boolean;
  position?: { primary: string; secondary: string };
}

export interface CombineSubtitlesResult {
  combined_path: string;
  languages: string[];
  format: string;
}

export async function combineEpisodeSubtitles(
  episodeId: number,
  payload: CombineSubtitlesPayload
): Promise<CombineSubtitlesResult> {
  const { data } = await api.post(`/library/episodes/${episodeId}/subtitles/combine`, payload);
  return data;
}

// ─── Subtitle Sidecar Management ─────────────────────────────────────────────

export async function listEpisodeTracks(
  epId: number,
  instance?: string | null
): Promise<import('@/lib/types').EpisodeTracksResponse> {
  const { data } = await api.get(`/library/episodes/${epId}/tracks`, {
    params: instanceParams(instance),
  });
  return data;
}

export async function extractTrack(
  epId: number,
  index: number,
  language?: string,
  instance?: string | null
): Promise<import('@/lib/types').ExtractTrackResult> {
  const body: Record<string, unknown> = {};
  if (language) body.language = language;
  const { data } = await api.post(`/library/episodes/${epId}/tracks/${index}/extract`, body, {
    params: instanceParams(instance),
  });
  return data;
}

export async function trackAsSource(
  epId: number,
  index: number
): Promise<import('@/lib/types').TrackAsSourceResult> {
  const { data } = await api.post(`/library/episodes/${epId}/tracks/${index}/use-as-source`);
  return data;
}

export async function detectDubtitle(
  epId: number,
  options?: { runTier2?: boolean; minScore?: number },
  instance?: string | null
): Promise<import('@/lib/types').DubtitleDetectionResult> {
  const body: Record<string, unknown> = {};
  if (options?.runTier2 !== undefined) body.run_tier2 = options.runTier2;
  if (options?.minScore !== undefined) body.min_score = options.minScore;
  const { data } = await api.post(`/library/episodes/${epId}/dubtitle/detect`, body, {
    params: instanceParams(instance),
  });
  return data;
}

/** Cached dubtitle result (from a prior detect or the scheduled sweep), or null if none. */
export async function getCachedDubtitle(
  epId: number,
  instance?: string | null
): Promise<import('@/lib/types').DubtitleDetectionResult | null> {
  const res = await api.get(`/library/episodes/${epId}/dubtitle`, {
    params: instanceParams(instance),
    validateStatus: s => s === 200 || s === 204,
  });
  return res.status === 204 ? null : res.data;
}

export async function removeTrackFromContainer(
  epId: number,
  index: number,
  subtitleTrackIndex?: number,
  instance?: string | null
): Promise<{ job_id: string; status: string }> {
  const body: Record<string, unknown> = {};
  if (subtitleTrackIndex !== undefined) body.subtitle_track_index = subtitleTrackIndex;
  const { data } = await api.post(
    `/library/episodes/${epId}/tracks/${index}/remove-from-container`,
    body,
    { params: instanceParams(instance) }
  );
  return data;
}

export async function setTrackDefault(
  epId: number,
  index: number,
  instance?: string | null
): Promise<{ changed: boolean; index: number; codec_type: string }> {
  const { data } = await api.post(`/library/episodes/${epId}/tracks/${index}/set-default`, undefined, {
    params: instanceParams(instance),
  });
  return data;
}

export async function getRemuxJob(
  jobId: string
): Promise<{
  job_id: string;
  status: string;
  result: Record<string, string> | null;
  error: string | null;
}> {
  const { data } = await api.get(`/remux/jobs/${jobId}`);
  return data;
}

export async function restoreRemuxBackup(
  backupPath: string,
  videoPath: string
): Promise<{ restored: string; backup_removed: string }> {
  const { data } = await api.post('/remux/backups/restore', {
    backup_path: backupPath,
    video_path: videoPath,
  });
  return data;
}

export interface RemuxBackupCleanupResult {
  /** Dry-run: files that WOULD be deleted (older than retention). */
  would_delete?: string[];
  /** Dry-run: count of `would_delete`. */
  count?: number;
  /** Real run: files actually deleted. */
  deleted?: string[];
  /** Real run: paths that errored. */
  errors?: string[];
  dry_run?: boolean;
}

/** Clean up remux .bak backups older than the configured retention. Pass
 *  `dryRun` to preview what would be deleted without touching anything. */
export async function cleanupRemuxBackups(dryRun: boolean): Promise<RemuxBackupCleanupResult> {
  const { data } = await api.post('/remux/backups/cleanup', { dry_run: dryRun });
  return data;
}

export async function listEpisodeSubtitles(
  epId: number,
  instance?: string | null
): Promise<{ subtitles: import('@/lib/types').SidecarSubtitle[]; video_path: string }> {
  const { data } = await api.get(`/library/episodes/${epId}/subtitles`, {
    params: instanceParams(instance),
  });
  return data;
}

export async function listSeriesSubtitles(
  seriesId: number,
  instance?: string | null
): Promise<{ subtitles: Record<string, import('@/lib/types').SidecarSubtitle[]> }> {
  const { data } = await api.get(`/library/series/${seriesId}/subtitles`, {
    params: instanceParams(instance),
  });
  return data;
}

export async function listMovieSubtitles(
  movieId: number,
  instance?: string | null
): Promise<{ subtitles: import('@/lib/types').SidecarSubtitle[]; video_path: string }> {
  const { data } = await api.get(`/library/movies/${movieId}/subtitles`, {
    params: instanceParams(instance),
  });
  return data;
}

/**
 * Moves subtitle files to the trash. The server answers 200 also when a file could
 * not be moved, so a refusal is thrown here: every caller reports success otherwise.
 */
export async function deleteSubtitles(
  paths: string[],
  blacklist = false
): Promise<{
  deleted: string[];
  failed: { path: string; error: string }[];
  blacklisted?: string[];
  not_blacklisted?: string[];
}> {
  const { data } = await api.delete('/library/subtitles', { data: { paths, blacklist } });
  if (data.failed?.length) throw new Error(data.failed[0].error);
  return data;
}

export async function exportSubtitleNfo(
  path: string
): Promise<{ status: string; nfo_path: string }> {
  const { data } = await api.post('/subtitles/export-nfo', null, { params: { path } });
  return data;
}

export async function batchDeleteSeriesSubtitles(
  seriesId: number,
  filter: { languages?: string[]; formats?: string[] },
  instance?: string | null
): Promise<{ deleted: number; failed: number }> {
  const { data } = await api.post(`/library/series/${seriesId}/subtitles/batch-delete`, filter, {
    params: instanceParams(instance),
  });
  return data;
}

export async function getSupportedLanguages(): Promise<
  { code: string; name: string; name_de?: string }[]
> {
  const { data } = await api.get('/languages');
  return data;
}

/** Returns a URL that triggers a browser download of a single subtitle file. */
export function getSubtitleDownloadUrl(path: string): string {
  return withBase(`/api/v1/subtitles/download?path=${encodeURIComponent(path)}`);
}

/** Downloads all subtitle sidecar files for a series as a ZIP. */
export async function exportSeriesSubtitles(
  seriesId: number,
  lang?: string,
  instance?: string | null
): Promise<void> {
  const { data, headers } = await api.get(`/series/${seriesId}/subtitles/export`, {
    params: { ...(lang ? { lang } : {}), ...instanceParams(instance) },
    responseType: 'blob',
  });
  const disposition: string = headers['content-disposition'] ?? '';
  const match = disposition.match(/filename[^;=\n]*=["']?([^"';\n]+)["']?/);
  const filename = match ? match[1].trim() : `series-${seriesId}-subtitles.zip`;
  const url = URL.createObjectURL(data as Blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/** Accept a file's low-score subtitles (one language or all) so they stop being flagged. */
export async function acceptSubtitleQuality(
  filePath: string,
  language?: string
): Promise<{ accepted: number; ignored: number }> {
  const response = await api.post('/library/subtitle-quality/accept', { file_path: filePath, language });
  return response.data;
}

export async function updateSeriesSettings(
  seriesId: number,
  settings: { absolute_order: boolean },
  instance?: string | null
): Promise<{ success: boolean }> {
  const response = await api.put(`/library/series/${seriesId}/settings`, settings, {
    params: instanceParams(instance),
  });
  return response.data;
}

// ─── Subtitle Backups (`.bak.<ext>` lifecycle) ──────────────────────────────

export async function listSubtitleBackups(
  opts: { series_path?: string } = {}
): Promise<SubtitleBackupListResponse> {
  const { data } = await api.get('/library/subtitle-backups', { params: opts });
  return data;
}

export async function cleanupSubtitleBackups(
  body: SubtitleBackupCleanupRequest
): Promise<SubtitleBackupCleanupResponse> {
  const { data } = await api.post('/library/subtitle-backups/cleanup', body);
  return data;
}

export async function batchExtractAllTracks(
  seriesId: number,
  instance?: string | null
): Promise<{ status: string }> {
  const { data } = await api.post(
    `/library/series/${seriesId}/batch-extract-tracks`,
    {},
    { params: instanceParams(instance) }
  );
  return data;
}

/** Writes an NFO sidecar next to every subtitle of the series (Sonarr or
 *  standalone). The single-file `/subtitles/export-nfo` route needs `?path=`
 *  and answered 400 to the `{series_id}` body this used to send. */
export async function exportSeriesNfo(
  seriesId: number,
  instance?: string | null
): Promise<{ status: string; exported: number; skipped: number }> {
  const { data } = await api.post(`/series/${seriesId}/subtitles/export-nfo`, undefined, {
    params: instanceParams(instance),
  });
  return data;
}

// ─── Fansub Preferences ──────────────────────────────────────────────────────

export async function getSeriesFansubPrefs(
  seriesId: number,
  instance?: string | null
): Promise<import('@/lib/types').SeriesFansubPrefs> {
  const { data } = await api.get(`/series/${seriesId}/fansub-prefs`, {
    params: instanceParams(instance),
  });
  return data;
}

export async function setSeriesFansubPrefs(
  seriesId: number,
  prefs: { preferred_groups: string[]; excluded_groups: string[]; bonus: number },
  instance?: string | null
): Promise<import('@/lib/types').SeriesFansubPrefs> {
  const { data } = await api.put(`/series/${seriesId}/fansub-prefs`, prefs, {
    params: instanceParams(instance),
  });
  return data;
}

export async function deleteSeriesFansubPrefs(
  seriesId: number,
  instance?: string | null
): Promise<void> {
  await api.delete(`/series/${seriesId}/fansub-prefs`, { params: instanceParams(instance) });
}

// ─── Series Audio Track Preference ────────────────────────────────────────

export async function getSeriesAudioPref(
  seriesId: number,
  instance?: string | null
): Promise<import('@/lib/types').SeriesAudioPref> {
  const { data } = await api.get(`/series/${seriesId}/audio-track-pref`, { params: instanceParams(instance) });
  return data;
}

export async function setSeriesAudioPref(
  seriesId: number,
  trackIndex: number | null
): Promise<import('@/lib/types').SeriesAudioPref> {
  const { data } = await api.put(`/series/${seriesId}/audio-track-pref`, {
    preferred_audio_track_index: trackIndex,
  });
  return data;
}
