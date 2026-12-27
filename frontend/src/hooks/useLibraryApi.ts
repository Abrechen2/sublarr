import { useMemo } from 'react'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import {
  getLibrary, getSeriesDetail, getLibraryInstances,
  getSeriesAudioPref, setSeriesAudioPref,
  runSubtitleTool, previewSubtitle,
  getSubtitleContent, saveSubtitleContent, getSubtitleBackup, validateSubtitle, parseSubtitleCues,
  compareSubtitles, advancedSync,
  getWaveform, extractAudio,
  checkSpelling, getSpellDictionaries,
  extractOCR, previewOCRFrame,
  getVideoChapters,
  getStreamingEnabled,
  batchAction,
  getSeriesFansubPrefs, setSeriesFansubPrefs, deleteSeriesFansubPrefs,
  updateSeriesSettings,
  rescanSeries,
  getMovieDetail,
  removeTrackFromContainer,
} from '@/api/client'
import {
  listMovieSubtitles, listSubtitleBackups, cleanupSubtitleBackups, acceptSubtitleQuality,
} from '@/api/library'
import type { LibraryInstanceSelection } from '@/api/library'
import { toast } from '@/components/shared/Toast'
import i18n from '@/i18n'
import type { BatchAction, SubtitleBackupCleanupRequest } from '@/lib/types'
import { useTranslation } from 'react-i18next'

// ─── Library ─────────────────────────────────────────────────────────────────

/** The library of the selected Sonarr/Radarr instances (none: the default ones). */
export function useLibrary(selection: LibraryInstanceSelection = {}) {
  const sonarrInstance = selection.sonarrInstance || null
  const radarrInstance = selection.radarrInstance || null
  const series = useQuery({
    queryKey: ['library', 'series', sonarrInstance],
    queryFn: async () => (await getLibrary({ sonarrInstance }, 'series')).series,
    staleTime: 60_000,
  })
  const movies = useQuery({
    queryKey: ['library', 'movies', radarrInstance],
    queryFn: async () => (await getLibrary({ radarrInstance }, 'movies')).movies,
    staleTime: 60_000,
  })
  const data = useMemo(() => ({
    series: series.data ?? [],
    movies: movies.data ?? [],
  }), [series.data, movies.data])
  return {
    data,
    isLoading: series.isLoading || movies.isLoading,
    isError: series.isError || movies.isError,
    refetch: () => Promise.all([series.refetch(), movies.refetch()]),
  }
}

/** The configured Sonarr/Radarr instances; more than one means ids can repeat (#69). */
export function useInstances() {
  return useQuery({
    queryKey: ['library-instances'],
    queryFn: getLibraryInstances,
    staleTime: 5 * 60_000,
  })
}

export function useSeriesDetail(seriesId: number | null, instance?: string | null) {
  return useQuery({
    queryKey: ['series', seriesId, instance ?? null],
    queryFn: () => getSeriesDetail(seriesId!, instance),
    enabled: seriesId !== null,
  })
}

// ─── Series Audio Track Preference ────────────────────────────────────────

export function useSeriesAudioPref(seriesId: number) {
  return useQuery({
    queryKey: ['series-audio-pref', seriesId],
    queryFn: () => getSeriesAudioPref(seriesId),
  })
}

export function useSetSeriesAudioPref(seriesId: number) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (trackIndex: number | null) => setSeriesAudioPref(seriesId, trackIndex),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['series-audio-pref', seriesId] }) },
  })
}

// ─── Subtitle Tools ──────────────────────────────────────────────────────────

export function useSubtitleTool() {
  return useMutation({
    mutationFn: ({ tool, params }: { tool: string; params: Record<string, unknown> }) =>
      runSubtitleTool(tool, params),
  })
}

export function usePreviewSubtitle() {
  return useMutation({
    mutationFn: (filePath: string) => previewSubtitle(filePath),
  })
}

export function useSubtitleContent(filePath: string | null) {
  return useQuery({
    queryKey: ['subtitle-content', filePath],
    queryFn: () => getSubtitleContent(filePath!),
    enabled: !!filePath,
    staleTime: 30_000,  // 30s cache — user can manually refresh if needed
  })
}

export function useSubtitleParse(filePath: string | null) {
  return useQuery({
    queryKey: ['subtitle-parse', filePath],
    queryFn: () => parseSubtitleCues(filePath!),
    enabled: !!filePath,
    staleTime: 30_000,  // Cue data unlikely to change frequently
  })
}

// Plan B8 — audio-track listing for the WaveformEditor track picker.
// Tracks rarely change for a given file; cache aggressively.
export function useAudioTracks(videoPath: string | null) {
  return useQuery({
    queryKey: ['audio-tracks', videoPath],
    queryFn: async () => {
      const { fetchAudioTracks } = await import('@/api/system/tools')
      return fetchAudioTracks(videoPath!)
    },
    enabled: !!videoPath,
    staleTime: 60 * 60 * 1000,  // 1h — audio streams don't change for a file
  })
}

// Plan B8 — keyframes (snap targets) and scene boundaries (markers).
// Both can take seconds on long videos, so cache for 1h per file.
export function useKeyframes(videoPath: string | null) {
  return useQuery({
    queryKey: ['keyframes', videoPath],
    queryFn: async () => {
      const { fetchKeyframes } = await import('@/api/system/tools')
      return fetchKeyframes(videoPath!)
    },
    enabled: !!videoPath,
    staleTime: 60 * 60 * 1000,
  })
}

export function useScenes(videoPath: string | null) {
  return useQuery({
    queryKey: ['scenes', videoPath],
    queryFn: async () => {
      const { fetchScenes } = await import('@/api/system/tools')
      return fetchScenes(videoPath!)
    },
    enabled: !!videoPath,
    staleTime: 60 * 60 * 1000,
  })
}

// VAD speech-activity segments (Waveform Phase 2). Same 1h cache as scenes —
// running VAD over a full episode's audio takes a moment.
export function useSpeech(videoPath: string | null) {
  return useQuery({
    queryKey: ['speech', videoPath],
    queryFn: async () => {
      const { fetchSpeech } = await import('@/api/system/tools')
      return fetchSpeech(videoPath!)
    },
    enabled: !!videoPath,
    staleTime: 60 * 60 * 1000,
  })
}

export function useSubtitleBackup(filePath: string | null) {
  return useQuery({
    queryKey: ['subtitle-backup', filePath],
    queryFn: () => getSubtitleBackup(filePath!),
    enabled: !!filePath,
  })
}

export function useSaveSubtitle() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ filePath, content, lastModified }: { filePath: string; content: string; lastModified: number }) =>
      saveSubtitleContent(filePath, content, lastModified),
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: ['subtitle-content', variables.filePath] })
      queryClient.invalidateQueries({ queryKey: ['subtitle-backup', variables.filePath] })
    },
  })
}

export function useValidateSubtitle() {
  return useMutation({
    mutationFn: ({ content, format, filePath }: { content: string; format?: string; filePath?: string }) =>
      validateSubtitle(content, format, filePath),
  })
}

// ─── Comparison ──────────────────────────────────────────────────────────────

export function useCompareSubtitles() {
  return useMutation({
    mutationFn: (filePaths: string[]) => compareSubtitles(filePaths),
  })
}

// ─── Sync ────────────────────────────────────────────────────────────────────

export function useAdvancedSync() {
  return useMutation({
    mutationFn: ({
      filePath,
      operation,
      params,
      preview,
      chapterRange,
    }: {
      filePath: string
      operation: 'offset' | 'speed' | 'framerate'
      params: Record<string, number>
      preview?: boolean
      chapterRange?: { start_ms: number; end_ms: number }
    }) => advancedSync(filePath, operation, params, preview, chapterRange),
  })
}

// ─── Audio ────────────────────────────────────────────────────────────────────

export function useWaveform(
  filePath: string | null,
  videoPath: string | null,
  audioTrackIndex?: number,
  enabled = true,
) {
  return useQuery({
    queryKey: ['waveform', filePath, videoPath, audioTrackIndex],
    queryFn: () => {
      if (!videoPath) throw new Error('Video path required')
      return getWaveform(videoPath, audioTrackIndex)
    },
    enabled: enabled && !!videoPath,
    staleTime: 5 * 60 * 1000, // 5 minutes
  })
}

export function useExtractAudio() {
  return useMutation({
    mutationFn: ({ filePath, audioTrackIndex }: { filePath: string; audioTrackIndex?: number }) =>
      extractAudio(filePath, audioTrackIndex),
  })
}

// ─── Spell Checking ───────────────────────────────────────────────────────────

export function useSpellCheck() {
  return useMutation({
    mutationFn: ({
      filePath,
      content,
      language,
      customWords,
    }: {
      filePath?: string
      content?: string
      language?: string
      customWords?: string[]
    }) => checkSpelling(filePath, content, language, customWords),
  })
}

export function useSpellDictionaries() {
  return useQuery({
    queryKey: ['spell-dictionaries'],
    queryFn: async () => {
      const result = await getSpellDictionaries()
      return result.dictionaries
    },
    staleTime: 10 * 60 * 1000, // 10 minutes
  })
}

// ─── OCR ───────────────────────────────────────────────────────────────────────

export function useExtractOCR() {
  return useMutation({
    mutationFn: ({
      filePath,
      streamIndex,
      language,
      startTime,
      endTime,
      interval,
    }: {
      filePath: string
      streamIndex: number
      language?: string
      startTime?: number
      endTime?: number
      interval?: number
    }) => extractOCR(filePath, streamIndex, language, startTime, endTime, interval),
  })
}

export function usePreviewOCRFrame() {
  return useMutation({
    mutationFn: ({
      filePath,
      timestamp,
      streamIndex,
    }: {
      filePath: string
      timestamp: number
      streamIndex?: number
    }) => previewOCRFrame(filePath, timestamp, streamIndex),
  })
}

// ─── v0.24.4 Chapter Sync ────────────────────────────────────────────────────

export function useVideoChapters(videoPath: string | undefined) {
  return useQuery({
    queryKey: ['video-chapters', videoPath],
    queryFn: () => getVideoChapters(videoPath!),
    enabled: !!videoPath,
    staleTime: 5 * 60 * 1000, // chapters rarely change — 5 min cache
  })
}

// ─── v0.29.0 Web Player ───────────────────────────────────────────────────────

export function useStreamingEnabled() {
  return useQuery({
    queryKey: ['streaming-enabled'],
    queryFn: getStreamingEnabled,
    staleTime: 60_000,
  })
}

// ─── Batch Actions ───────────────────────────────────────────────────────────

export function useBatchAction() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ itemIds, action }: { itemIds: number[]; action: BatchAction }) =>
      batchAction(itemIds, action),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['wanted'] })
      qc.invalidateQueries({ queryKey: ['library'] })
    },
  })
}

// ─── Fansub Preferences ──────────────────────────────────────────────────────

/** ``null`` disables the query. Negative ids are standalone series. */
export function useSeriesFansubPrefs(seriesId: number | null, instance?: string | null) {
  return useQuery({
    queryKey: ['series-fansub-prefs', seriesId, instance ?? null],
    queryFn: () => getSeriesFansubPrefs(seriesId as number, instance),
    enabled: seriesId != null,
  })
}

export function useSetSeriesFansubPrefs(seriesId: number, instance?: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (prefs: { preferred_groups: string[]; excluded_groups: string[]; bonus: number }) =>
      setSeriesFansubPrefs(seriesId, prefs, instance),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['series-fansub-prefs', seriesId] })
    },
  })
}

export function useDeleteSeriesFansubPrefs(seriesId: number, instance?: string | null) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => deleteSeriesFansubPrefs(seriesId, instance),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['series-fansub-prefs', seriesId] })
    },
  })
}

// --- Phase 25-02: AniDB Absolute Episode Order ---

export function useUpdateSeriesSettings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ seriesId, settings, instance }: { seriesId: number; settings: { absolute_order: boolean }; instance?: string | null }) =>
      updateSeriesSettings(seriesId, settings, instance),
    onSuccess: (_, { seriesId }) => {
      queryClient.invalidateQueries({ queryKey: ['series', seriesId] })
    },
  })
}

export function useAcceptSubtitleQuality() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ filePath, language }: { filePath: string; language?: string }) =>
      acceptSubtitleQuality(filePath, language),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['series'] })
      void queryClient.invalidateQueries({ queryKey: ['wanted'] })
      void queryClient.invalidateQueries({ queryKey: ['wanted-summary'] })
    },
  })
}

export function useRescanSeries() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (seriesId: number) => rescanSeries(seriesId),
    onSuccess: (_data, seriesId) => {
      void qc.invalidateQueries({ queryKey: ['series', seriesId] })
      void qc.invalidateQueries({ queryKey: ['library'] })
    },
  })
}

export function useMovieDetail(movieId: number | null, instance?: string | null) {
  return useQuery({
    queryKey: ['movie', movieId, instance ?? null],
    queryFn: () => (movieId != null ? getMovieDetail(movieId, instance) : Promise.resolve(null)),
    enabled: movieId != null,
  })
}

export function useMovieSubtitles(movieId: number | null, instance?: string | null) {
  return useQuery({
    queryKey: ['movie-subtitles', movieId, instance ?? null],
    queryFn: () => listMovieSubtitles(movieId!, instance),
    enabled: movieId != null,
  })
}

// ─── Remux ────────────────────────────────────────────────────────────────────

export function useRemoveTrackFromContainer() {
  const { t: tText } = useTranslation('common')
  return useMutation({
    mutationFn: ({ epId, trackIndex, subtitleTrackIndex }: {
      epId: number
      trackIndex: number
      subtitleTrackIndex?: number
    }) => removeTrackFromContainer(epId, trackIndex, subtitleTrackIndex),
    onSuccess: (r) => toast(i18n.t('common:texts.useLibraryApi.remuxStarted') + `: ${r.job_id}`),
    onError: () => toast(tText('texts.useLibraryApi.failedToStartRemuxJob'), 'error'),
  })
}


// ─── Subtitle Backups (`.bak.<ext>` lifecycle) ──────────────────────────────

export function useSubtitleBackups(opts: { seriesPath?: string } = {}) {
  return useQuery({
    queryKey: ['subtitleBackups', opts.seriesPath ?? 'all'],
    queryFn: () => listSubtitleBackups(
      opts.seriesPath ? { series_path: opts.seriesPath } : {}
    ),
    staleTime: 30_000,
  })
}

export function useCleanupSubtitleBackups() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: SubtitleBackupCleanupRequest) => cleanupSubtitleBackups(body),
    onSuccess: (result, variables) => {
      // Skip toast on dry runs — caller renders the preview directly
      if (variables.dry_run) return
      const deleted = result.deleted.length
      const orphans = result.orphans_purged
      toast(i18n.t('settings:subtitle_backups.toast.purged', { deleted, orphans }), 'success')
      qc.invalidateQueries({ queryKey: ['subtitleBackups'] })
    },
    onError: () => toast(i18n.t('settings:subtitle_backups.toast.purge_failed'), 'error'),
  })
}
