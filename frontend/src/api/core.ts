import type { AuthStatus } from '@/lib/types'
import axios from 'axios'
import i18n from '@/i18n'
import { toast } from '@/components/shared/Toast'
import { basePath, withBase } from '@/basePath'
import { markRestorePaused } from '@/lib/restorePause'

export const api = axios.create({
  // basePath is '' at the root; under a reverse-proxy prefix it makes the
  // API calls land on the same prefix the page itself was served from.
  baseURL: `${basePath}/api/v1`,
  // X-Requested-With marks the request as the app's own: another site cannot
  // send a custom header without a CORS preflight, so the backend's origin
  // check (#77 N-1) never has to compare hosts for it — which a reverse proxy
  // rewriting the Host header would get wrong.
  headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'XMLHttpRequest' },
})

// Add API key interceptor if configured
api.interceptors.request.use((config) => {
  const apiKey = localStorage.getItem('sublarr_api_key')
  if (apiKey) {
    config.headers['X-Api-Key'] = apiKey
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  (error) => {
    // UI development without a backend: mock data for failed reads, and only
    // when asked for with VITE_MOCK_API=true. It used to answer every failed
    // request in dev — a refused PUT /config looked like a successful save in
    // local testing (#61 A32).
    const method = (error.config?.method || 'get').toLowerCase()
    const code = error.response?.data?.code
    if (code === 'restore_paused' || code === 'restore_busy') {
      if (code === 'restore_paused') markRestorePaused()
      // Background polling must neither flood the UI nor mask a 503 with mock data.
      if (method !== 'get' && method !== 'head') toast(i18n.t(code), 'info')
      return Promise.reject(error)
    }
    if (
      import.meta.env.DEV &&
      import.meta.env.VITE_MOCK_API === 'true' &&
      method === 'get' &&
      (error.code === 'ERR_NETWORK' || [404, 500, 502, 503, 504].includes(error.response?.status))
    ) {
      const url = error.config.url || ''
      console.log(`[MOCK] Returning mock data for failed request: ${url}`)

      if (url.includes('/auth/bootstrap')) return Promise.resolve({ data: { api_key: 'mock-key' } })
      if (url.includes('/auth/setup')) return Promise.resolve({ data: { status: 'success' } })
      if (url.includes('/auth/status')) return Promise.resolve({ data: { setup_required: false, configured: true } })
      if (url.includes('/onboarding/status')) {
        return Promise.resolve({ data: {
          completed: true, has_sonarr: true, has_radarr: true, has_ollama: true, has_providers: true
        } })
      }

      if (url.includes('/config')) {
        return Promise.resolve({ data: {
          source_language: 'en', target_language: 'de', media_path: '/media', port: 5765, log_level: 'INFO'
        } })
      }
      if (url.includes('/providers/stats')) {
        return Promise.resolve({ data: { cache: {} } })
      }
      if (url.includes('/providers')) {
        return Promise.resolve({ data: {
          providers: [
            { name: 'Jimaku', enabled: true, healthy: true, stats: { success_rate: 89 } },
            { name: 'OpenSubs', enabled: true, healthy: true, stats: { success_rate: 76 } },
            { name: 'Subdl', enabled: true, healthy: true, stats: { success_rate: 65 } },
            { name: 'Animetosho', enabled: true, healthy: true, stats: { success_rate: 42 } },
          ]
        } })
      }
      if (url.includes('/health')) {
        return Promise.resolve({ data: {
          services: {
            sonarr: 'Connected',
            radarr: 'Connected',
            automation: 'Running',
            translation: 'Off'
          }
        } })
      }
      if (url.includes('/cleanup/rules')) {
        return Promise.resolve({ data: [] })
      }
      if (url.includes('/cleanup/stats')) {
        return Promise.resolve({ data: {
          total_files: 0, total_size_bytes: 0, by_format: [],
          duplicate_files: 0, duplicate_size_bytes: 0, potential_savings_bytes: 0, trends: []
        } })
      }
      if (url.includes('/stats')) {
        return Promise.resolve({ data: {
          total_subtitles: 12,
          downloads_today: 2,
          average_score: 92.4,
          low_score_count: 1
        } })
      }
      if (url.includes('/wanted/summary')) {
        return Promise.resolve({ data: { total: 1 } })
      }
      if (url.includes('/wanted')) {
        return Promise.resolve({ data: { items: [], total: 0 } })
      }
      if (url.includes('/jobs')) {
        return Promise.resolve({ data: {
          data: [
            { id: '1', status: 'completed', file_path: '/media/Anime/Solo Leveling/S01E01.mkv', created_at: new Date().toISOString() },
            { id: '2', status: 'completed', file_path: '/media/Anime/Jujutsu Kaisen/S02E05.mkv', created_at: new Date(Date.now()-60000).toISOString() },
            { id: '3', status: 'completed', file_path: '/media/Anime/Mushoku Tensei/S02E11.mkv', created_at: new Date(Date.now()-120000).toISOString() },
          ],
          total: 3
        } })
      }

      if (url.includes('/filter-presets')) {
        return Promise.resolve({ data: [] })
      }

      // Fallback empty object for other fails
      return Promise.resolve({ data: {} })
    }

    if (error.response?.status === 401 && !error.config.url?.includes('/auth/')) {
      // A 401 despite a stored key means the key is stale (e.g. the backend
      // regenerated it). Drop it so bootstrapApiKey() fetches a fresh one on
      // the reload — otherwise its early-return keeps re-sending the dead key
      // and the app loops between /login and the dashboard forever.
      localStorage.removeItem('sublarr_api_key')
      // Only hard-navigate when we are NOT already on /login. Redirecting
      // /login → /login is a full page reload, so a single background 401
      // (e.g. a request that raced the freshly-issued session cookie) puts
      // the UI into an endless reload loop instead of showing the form once.
      // Under a reverse-proxy prefix the login page lives at <prefix>/login,
      // like every other URL here (#61 A31).
      const login = withBase('/login')
      if (window.location.pathname !== login) {
        window.location.href = login
      }
    }
    return Promise.reject(error)
  }
)

/**
 * Bootstrap: fetch the API key from the backend on first load.
 * The /auth/bootstrap endpoint is only accessible from localhost or an
 * authenticated UI session, so the key is never exposed to external callers.
 * Once retrieved it is stored in localStorage and picked up by the interceptor.
 *
 * When UI auth is disabled, /auth/login establishes a session cookie without
 * a password for clients on the local network — calling it first lets
 * /auth/bootstrap succeed over LAN instead of only from localhost.
 */
let pendingBootstrap: Promise<void> | undefined

export function bootstrapApiKey(onVerifiedSession?: (status: AuthStatus) => void): Promise<void> {
  if (!pendingBootstrap) {
    const run = () => establishSession(onVerifiedSession)
    pendingBootstrap = (navigator.locks
      ? navigator.locks.request('sublarr-session:' + basePath, run)
      : run()).finally(() => { pendingBootstrap = undefined })
  }
  return pendingBootstrap
}

async function establishSession(onVerifiedSession?: (status: AuthStatus) => void): Promise<void> {
  const retryKey = 'sublarr:login-retry:' + basePath
  // The session matters even with a stored key: installing plugins accepts a
  // signed-in session but not the API key alone (#71).
  try {
    const status = await axios.get<AuthStatus>(withBase('/api/v1/auth/status'))
    // Seed only an existing, unchanged session. After login or setup the guard must recheck.
    if (status.data?.configured === true && status.data.authenticated === true &&
        typeof status.data.enabled === 'boolean') {
      onVerifiedSession?.(status.data)
    }
    if (status.data?.enabled === false && status.data?.configured && !status.data?.authenticated) {
      if (Number(localStorage.getItem(retryKey)) > Date.now()) return
      await axios.post(withBase('/api/v1/auth/login'), {}, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
    }
      localStorage.removeItem(retryKey)
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 429) {
      const header = error.response.headers?.['retry-after']
      const seconds = Number(header)
      const until = seconds > 0 ? Date.now() + seconds * 1000 : Date.parse(header)
      localStorage.setItem(retryKey, String(until > Date.now() ? until : Date.now() + 60_000))
      return
    }
    // Status check failed or sign-in refused (outside the local network) —
    // still attempt bootstrap below as-is
  }
  if (localStorage.getItem('sublarr_api_key')) return
  try {
    const res = await axios.get(withBase('/api/v1/auth/bootstrap'))
    const key: string = res.data?.api_key
    if (key) {
      localStorage.setItem('sublarr_api_key', key)
    }
  } catch {
    // Non-local access or auth required — key must be set manually
  }
}
