import { AUTOMATION_MODE_KEYS, AUTOMATION_SWITCH_KEYS } from './automationSwitches'

/** What the install is already configured with, as the wizard's form values.
 *  The wizard shows these and writes only what the user changes, so a re-run
 *  never replaces a saved value with one of its own defaults. */

// What GET /config sends instead of a stored secret.
const MASKED = '***configured***'

const TEXT_KEYS = [
  'sonarr_url', 'sonarr_api_key', 'radarr_url', 'radarr_api_key', 'path_mapping',
  'opensubtitles_api_key', 'jimaku_api_key', 'subdl_api_key',
  'target_language', 'target_language_name', 'source_language', 'source_language_name',
  'tmdb_api_key', 'tvdb_api_key',
] as const

export function fromConfig(config: Record<string, unknown>): {
  values: Record<string, string>
  /** Secrets that are set but not readable. */
  stored: string[]
} {
  const values: Record<string, string> = {}
  const stored: string[] = []
  for (const key of TEXT_KEYS) {
    const value = config[key]
    if (value === MASKED) {
      stored.push(key)
      values[key] = ''
    } else if (value !== undefined && value !== null) {
      values[key] = String(value)
    }
  }
  if (config.wanted_search_interval_hours !== undefined) {
    const hours = Number(config.wanted_search_interval_hours)
    values.automation_enabled = hours > 0 ? 'true' : 'false'
    if (hours > 0) values.search_interval_hours = String(hours)
  }
  for (const key of ['upgrade_enabled', ...AUTOMATION_SWITCH_KEYS, ...AUTOMATION_MODE_KEYS]) {
    if (config[key] !== undefined) values[key] = String(config[key])
  }
  return { values, stored }
}

/** The values the user changed. The toggle and the interval make up one
 *  setting, so either one takes both along. */
export function touchedValues(
  values: Record<string, string>,
  touched: ReadonlySet<string>,
): Record<string, string> {
  const keys = new Set(touched)
  if (keys.has('automation_enabled') || keys.has('search_interval_hours')) {
    keys.add('automation_enabled')
    keys.add('search_interval_hours')
  }
  return Object.fromEntries(Object.entries(values).filter(([k]) => keys.has(k)))
}
