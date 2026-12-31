/**
 * What's-New content (V1.6 #5), keyed to backend/VERSION.
 *
 * When the running version (from /health) matches a key here (ignoring any
 * pre-release suffix) and the user hasn't seen it, the WhatsNewModal auto-opens
 * once. Highlight copy lives in i18n under the `common` namespace `whatsnew.*`.
 */
import type { LucideIcon } from 'lucide-react'
import {
  Layers, Columns2, BarChart3, Upload, ShieldCheck, KeyRound,
  Zap, Rocket, Activity, AudioLines, SlidersHorizontal, LogIn, FileDown,
  PauseCircle, Languages, Globe, Gauge, Search, Copy, Trash2, Captions, Wrench,
  Server, Trophy, DatabaseZap, Replace, History, Lightbulb,
} from 'lucide-react'

export interface WhatsNewItem {
  icon: LucideIcon
  titleKey: string
  descKey: string
}

export const WHATS_NEW: Record<string, WhatsNewItem[]> = {
  '2.1.1': [
    { icon: Captions, titleKey: 'whatsnew.v211.move_title', descKey: 'whatsnew.v211.move_desc' },
    { icon: Search, titleKey: 'whatsnew.v211.plot_title', descKey: 'whatsnew.v211.plot_desc' },
    { icon: History, titleKey: 'whatsnew.v211.undo_title', descKey: 'whatsnew.v211.undo_desc' },
  ],
  '2.1.0': [
    { icon: ShieldCheck, titleKey: 'whatsnew.v210.sync_title', descKey: 'whatsnew.v210.sync_desc' },
    { icon: AudioLines, titleKey: 'whatsnew.v210.speech_title', descKey: 'whatsnew.v210.speech_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v210.bazarr_title', descKey: 'whatsnew.v210.bazarr_desc' },
  ],
  '2.0.2': [
    { icon: Captions, titleKey: 'whatsnew.v202.signs_title', descKey: 'whatsnew.v202.signs_desc' },
    { icon: Zap, titleKey: 'whatsnew.v202.library_title', descKey: 'whatsnew.v202.library_desc' },
    { icon: Languages, titleKey: 'whatsnew.v202.german_title', descKey: 'whatsnew.v202.german_desc' },
  ],
  '2.0.1': [
    { icon: LogIn, titleKey: 'whatsnew.v201.login_title', descKey: 'whatsnew.v201.login_desc' },
    { icon: Search, titleKey: 'whatsnew.v201.dialogue_title', descKey: 'whatsnew.v201.dialogue_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v201.safety_title', descKey: 'whatsnew.v201.safety_desc' },
  ],
  '2.0.0': [
    { icon: Captions, titleKey: 'whatsnew.v200.studio_title', descKey: 'whatsnew.v200.studio_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v200.mcp_title', descKey: 'whatsnew.v200.mcp_desc' },
    { icon: Languages, titleKey: 'whatsnew.v200.format_title', descKey: 'whatsnew.v200.format_desc' },
  ],
  '1.24.1': [
    { icon: Activity, titleKey: 'whatsnew.v1241.live_title', descKey: 'whatsnew.v1241.live_desc' },
    { icon: Wrench, titleKey: 'whatsnew.v1241.repair_title', descKey: 'whatsnew.v1241.repair_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1241.sync_title', descKey: 'whatsnew.v1241.sync_desc' },
  ],
  '1.24.0': [
    { icon: History, titleKey: 'whatsnew.v1240.history_title', descKey: 'whatsnew.v1240.history_desc' },
    { icon: BarChart3, titleKey: 'whatsnew.v1240.stats_title', descKey: 'whatsnew.v1240.stats_desc' },
    { icon: Lightbulb, titleKey: 'whatsnew.v1240.examples_title', descKey: 'whatsnew.v1240.examples_desc' },
    { icon: Server, titleKey: 'whatsnew.v1240.instances_title', descKey: 'whatsnew.v1240.instances_desc' },
    { icon: Replace, titleKey: 'whatsnew.v1240.upgrade_title', descKey: 'whatsnew.v1240.upgrade_desc' },
    { icon: Trophy, titleKey: 'whatsnew.v1240.ranking_title', descKey: 'whatsnew.v1240.ranking_desc' },
    { icon: DatabaseZap, titleKey: 'whatsnew.v1240.guard_title', descKey: 'whatsnew.v1240.guard_desc' },
    { icon: Search, titleKey: 'whatsnew.v1240.audits_title', descKey: 'whatsnew.v1240.audits_desc' },
    { icon: Wrench, titleKey: 'whatsnew.v1240.sweep_title', descKey: 'whatsnew.v1240.sweep_desc' },
    { icon: Trash2, titleKey: 'whatsnew.v1240.signs_title', descKey: 'whatsnew.v1240.signs_desc' },
    { icon: AudioLines, titleKey: 'whatsnew.v1240.audio_title', descKey: 'whatsnew.v1240.audio_desc' },
    { icon: Captions, titleKey: 'whatsnew.v1240.player_title', descKey: 'whatsnew.v1240.player_desc' },
  ],
  '1.22.1': [
    { icon: ShieldCheck, titleKey: 'whatsnew.v1221.guard_title', descKey: 'whatsnew.v1221.guard_desc' },
  ],
  '1.20.0': [
    { icon: Wrench, titleKey: 'whatsnew.v1200.repair_title', descKey: 'whatsnew.v1200.repair_desc' },
    { icon: Search, titleKey: 'whatsnew.v1200.anime_title', descKey: 'whatsnew.v1200.anime_desc' },
    { icon: Globe, titleKey: 'whatsnew.v1200.providers_title', descKey: 'whatsnew.v1200.providers_desc' },
    { icon: SlidersHorizontal, titleKey: 'whatsnew.v1200.switches_title', descKey: 'whatsnew.v1200.switches_desc' },
    { icon: Copy, titleKey: 'whatsnew.v1200.cleanup_title', descKey: 'whatsnew.v1200.cleanup_desc' },
  ],
  '1.17.0': [
    { icon: Languages, titleKey: 'whatsnew.v1170.encoding_title', descKey: 'whatsnew.v1170.encoding_desc' },
    { icon: Search, titleKey: 'whatsnew.v1170.episode_title', descKey: 'whatsnew.v1170.episode_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1170.repair_title', descKey: 'whatsnew.v1170.repair_desc' },
    { icon: Layers, titleKey: 'whatsnew.v1170.mapping_title', descKey: 'whatsnew.v1170.mapping_desc' },
  ],
  '1.16.0': [
    { icon: Search, titleKey: 'whatsnew.v1160.catalog_title', descKey: 'whatsnew.v1160.catalog_desc' },
    { icon: Languages, titleKey: 'whatsnew.v1160.languages_title', descKey: 'whatsnew.v1160.languages_desc' },
    { icon: Captions, titleKey: 'whatsnew.v1160.sync_title', descKey: 'whatsnew.v1160.sync_desc' },
    { icon: Zap, titleKey: 'whatsnew.v1160.plex_title', descKey: 'whatsnew.v1160.plex_desc' },
  ],
  '1.15.2': [
    { icon: Captions, titleKey: 'whatsnew.v1152.overlap_title', descKey: 'whatsnew.v1152.overlap_desc' },
  ],
  '1.15.1': [
    { icon: Captions, titleKey: 'whatsnew.v1151.ass_title', descKey: 'whatsnew.v1151.ass_desc' },
    { icon: Zap, titleKey: 'whatsnew.v1151.backup_title', descKey: 'whatsnew.v1151.backup_desc' },
  ],
  '1.15.0': [
    { icon: Captions, titleKey: 'whatsnew.v1150.trackpolicy_title', descKey: 'whatsnew.v1150.trackpolicy_desc' },
    { icon: Gauge, titleKey: 'whatsnew.v1150.sweep_title', descKey: 'whatsnew.v1150.sweep_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v1150.privacy_title', descKey: 'whatsnew.v1150.privacy_desc' },
    { icon: Search, titleKey: 'whatsnew.v1150.search_title', descKey: 'whatsnew.v1150.search_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1150.upgrade_title', descKey: 'whatsnew.v1150.upgrade_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v1150.subdl_title', descKey: 'whatsnew.v1150.subdl_desc' },
    { icon: Layers, titleKey: 'whatsnew.v1150.season_title', descKey: 'whatsnew.v1150.season_desc' },
    { icon: Rocket, titleKey: 'whatsnew.v1150.bazarr_title', descKey: 'whatsnew.v1150.bazarr_desc' },
  ],
  '1.14.5': [
    { icon: Layers, titleKey: 'whatsnew.v1145.loop_title', descKey: 'whatsnew.v1145.loop_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1145.upgrade_title', descKey: 'whatsnew.v1145.upgrade_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v1145.subsource_title', descKey: 'whatsnew.v1145.subsource_desc' },
  ],
  '1.14.4': [
    { icon: Trash2, titleKey: 'whatsnew.v1144.cleanup_title', descKey: 'whatsnew.v1144.cleanup_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1144.perms_title', descKey: 'whatsnew.v1144.perms_desc' },
    { icon: Copy, titleKey: 'whatsnew.v1144.alias_title', descKey: 'whatsnew.v1144.alias_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v1144.restore_title', descKey: 'whatsnew.v1144.restore_desc' },
    { icon: Layers, titleKey: 'whatsnew.v1144.mobile_title', descKey: 'whatsnew.v1144.mobile_desc' },
    { icon: PauseCircle, titleKey: 'whatsnew.v1144.automation_title', descKey: 'whatsnew.v1144.automation_desc' },
    { icon: Languages, titleKey: 'whatsnew.v1144.ass_title', descKey: 'whatsnew.v1144.ass_desc' },
  ],
  '1.14.3': [
    { icon: Copy, titleKey: 'whatsnew.v1143.dedup_title', descKey: 'whatsnew.v1143.dedup_desc' },
    { icon: Languages, titleKey: 'whatsnew.v1143.mt_title', descKey: 'whatsnew.v1143.mt_desc' },
    { icon: Globe, titleKey: 'whatsnew.v1143.direction_title', descKey: 'whatsnew.v1143.direction_desc' },
    { icon: Layers, titleKey: 'whatsnew.v1143.embedded_title', descKey: 'whatsnew.v1143.embedded_desc' },
    { icon: Rocket, titleKey: 'whatsnew.v1143.bulk_title', descKey: 'whatsnew.v1143.bulk_desc' },
  ],
  '1.14.2': [
    { icon: ShieldCheck, titleKey: 'whatsnew.v1142.image_title', descKey: 'whatsnew.v1142.image_desc' },
    { icon: Search, titleKey: 'whatsnew.v1142.anime_title', descKey: 'whatsnew.v1142.anime_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v1142.subsource_title', descKey: 'whatsnew.v1142.subsource_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1142.scan_title', descKey: 'whatsnew.v1142.scan_desc' },
    { icon: SlidersHorizontal, titleKey: 'whatsnew.v1142.cleanup_title', descKey: 'whatsnew.v1142.cleanup_desc' },
  ],
  '1.14.1': [
    { icon: Languages, titleKey: 'whatsnew.v1141.translate_title', descKey: 'whatsnew.v1141.translate_desc' },
    { icon: Search, titleKey: 'whatsnew.v1141.search_title', descKey: 'whatsnew.v1141.search_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v1141.srt_title', descKey: 'whatsnew.v1141.srt_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1141.health_title', descKey: 'whatsnew.v1141.health_desc' },
    { icon: SlidersHorizontal, titleKey: 'whatsnew.v1141.config_title', descKey: 'whatsnew.v1141.config_desc' },
    { icon: Globe, titleKey: 'whatsnew.v1141.providers_title', descKey: 'whatsnew.v1141.providers_desc' },
    { icon: Zap, titleKey: 'whatsnew.v1141.scrapers_title', descKey: 'whatsnew.v1141.scrapers_desc' },
  ],
  '1.14.0': [
    { icon: Globe, titleKey: 'whatsnew.v1140.baseurl_title', descKey: 'whatsnew.v1140.baseurl_desc' },
    { icon: SlidersHorizontal, titleKey: 'whatsnew.v1140.settings_title', descKey: 'whatsnew.v1140.settings_desc' },
    { icon: Upload, titleKey: 'whatsnew.v1140.import_title', descKey: 'whatsnew.v1140.import_desc' },
    { icon: Languages, titleKey: 'whatsnew.v1140.memory_title', descKey: 'whatsnew.v1140.memory_desc' },
    { icon: Gauge, titleKey: 'whatsnew.v1140.mediagate_title', descKey: 'whatsnew.v1140.mediagate_desc' },
  ],
  '1.13.4': [
    { icon: Languages, titleKey: 'whatsnew.v1134.breaks_title', descKey: 'whatsnew.v1134.breaks_desc' },
    { icon: AudioLines, titleKey: 'whatsnew.v1134.songs_title', descKey: 'whatsnew.v1134.songs_desc' },
    { icon: Layers, titleKey: 'whatsnew.v1134.split_title', descKey: 'whatsnew.v1134.split_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1134.syncbak_title', descKey: 'whatsnew.v1134.syncbak_desc' },
  ],
  '1.13.3': [
    { icon: Languages, titleKey: 'whatsnew.v1133.breaker_title', descKey: 'whatsnew.v1133.breaker_desc' },
  ],
  '1.13.0': [
    { icon: Languages, titleKey: 'whatsnew.v1130.language_excludes_title', descKey: 'whatsnew.v1130.language_excludes_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v1130.titlovi_title', descKey: 'whatsnew.v1130.titlovi_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v1130.shoko_title', descKey: 'whatsnew.v1130.shoko_desc' },
  ],
  '1.12.2': [
    { icon: Languages, titleKey: 'whatsnew.v1122.translation_retry_title', descKey: 'whatsnew.v1122.translation_retry_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1122.file_missing_title', descKey: 'whatsnew.v1122.file_missing_desc' },
    { icon: Gauge, titleKey: 'whatsnew.v1122.opensubtitles_test_title', descKey: 'whatsnew.v1122.opensubtitles_test_desc' },
  ],
  '1.12.1': [
    { icon: Languages, titleKey: 'whatsnew.v1121.search_translate_title', descKey: 'whatsnew.v1121.search_translate_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1121.queue_orphan_title', descKey: 'whatsnew.v1121.queue_orphan_desc' },
    { icon: PauseCircle, titleKey: 'whatsnew.v1121.cancel_title', descKey: 'whatsnew.v1121.cancel_desc' },
    { icon: Gauge, titleKey: 'whatsnew.v1121.grace_title', descKey: 'whatsnew.v1121.grace_desc' },
    { icon: Zap, titleKey: 'whatsnew.v1121.webhook_title', descKey: 'whatsnew.v1121.webhook_desc' },
  ],
  '1.12.0': [
    { icon: Search, titleKey: 'whatsnew.v1120.sidecar_queue_title', descKey: 'whatsnew.v1120.sidecar_queue_desc' },
    { icon: PauseCircle, titleKey: 'whatsnew.v1120.startup_search_title', descKey: 'whatsnew.v1120.startup_search_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1120.automation_timeout_title', descKey: 'whatsnew.v1120.automation_timeout_desc' },
  ],
  '1.11.2': [
    { icon: Search, titleKey: 'whatsnew.v1112.search_stall_title', descKey: 'whatsnew.v1112.search_stall_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v1112.logs_title', descKey: 'whatsnew.v1112.logs_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1112.next_run_title', descKey: 'whatsnew.v1112.next_run_desc' },
  ],
  '1.11.1': [
    { icon: Activity, titleKey: 'whatsnew.v1111.provider_test_title', descKey: 'whatsnew.v1111.provider_test_desc' },
  ],
  '1.11.0': [
    { icon: Languages, titleKey: 'whatsnew.v1110.sweep_title', descKey: 'whatsnew.v1110.sweep_desc' },
    { icon: Globe, titleKey: 'whatsnew.v1110.deepl_title', descKey: 'whatsnew.v1110.deepl_desc' },
    { icon: Gauge, titleKey: 'whatsnew.v1110.limits_title', descKey: 'whatsnew.v1110.limits_desc' },
    { icon: Search, titleKey: 'whatsnew.v1110.upgrade_title', descKey: 'whatsnew.v1110.upgrade_desc' },
  ],
  '1.10.0': [
    { icon: AudioLines, titleKey: 'whatsnew.v1100.waveform_title', descKey: 'whatsnew.v1100.waveform_desc' },
    { icon: Activity, titleKey: 'whatsnew.v1100.decision_title', descKey: 'whatsnew.v1100.decision_desc' },
    { icon: SlidersHorizontal, titleKey: 'whatsnew.v1100.scoring_title', descKey: 'whatsnew.v1100.scoring_desc' },
    { icon: LogIn, titleKey: 'whatsnew.v1100.login_title', descKey: 'whatsnew.v1100.login_desc' },
    { icon: FileDown, titleKey: 'whatsnew.v1100.export_title', descKey: 'whatsnew.v1100.export_desc' },
    { icon: PauseCircle, titleKey: 'whatsnew.v1100.pause_title', descKey: 'whatsnew.v1100.pause_desc' },
  ],
  '1.9.4': [
    { icon: Zap, titleKey: 'whatsnew.v194.speed_title', descKey: 'whatsnew.v194.speed_desc' },
    { icon: Rocket, titleKey: 'whatsnew.v194.load_title', descKey: 'whatsnew.v194.load_desc' },
    { icon: Activity, titleKey: 'whatsnew.v194.load2_title', descKey: 'whatsnew.v194.load2_desc' },
    { icon: BarChart3, titleKey: 'whatsnew.v194.stats_title', descKey: 'whatsnew.v194.stats_desc' },
  ],
  '1.6.0': [
    { icon: Layers, titleKey: 'whatsnew.v160.combined_title', descKey: 'whatsnew.v160.combined_desc' },
    { icon: Columns2, titleKey: 'whatsnew.v160.sync_compare_title', descKey: 'whatsnew.v160.sync_compare_desc' },
    { icon: BarChart3, titleKey: 'whatsnew.v160.statistics_title', descKey: 'whatsnew.v160.statistics_desc' },
    { icon: Upload, titleKey: 'whatsnew.v160.upload_title', descKey: 'whatsnew.v160.upload_desc' },
    { icon: ShieldCheck, titleKey: 'whatsnew.v160.proxy_auth_title', descKey: 'whatsnew.v160.proxy_auth_desc' },
    { icon: KeyRound, titleKey: 'whatsnew.v160.encryption_title', descKey: 'whatsnew.v160.encryption_desc' },
  ],
}

/** Normalise a running version ("1.6.0-beta") to a content key ("1.6.0"). */
export function versionKey(version: string | undefined): string | null {
  if (!version) return null
  const base = version.trim().replace(/^v/, '').split(/[-+]/)[0]
  return Object.prototype.hasOwnProperty.call(WHATS_NEW, base) ? base : null
}
