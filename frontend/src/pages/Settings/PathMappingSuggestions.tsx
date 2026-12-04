import { useState } from 'react'
import { Loader2, Wand2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { getPathMappingSuggestions, type PathMappingSuggestions } from '@/api/pathMapping'

/** Adds ``pair`` to a ``remote=local;remote=local`` value unless already there. */
export function applySuggestion(value: string, pair: string): string {
  const pairs = value.split(';').filter((p) => p.trim())
  const remote = pair.split('=')[0]
  if (pairs.some((p) => p === pair || p.split('=')[0] === remote)) return value
  return [...pairs, pair].join(';')
}

/**
 * "Suggest from media server": lists proposals with their evidence. Apply only
 * fills the mapping field; nothing is saved by this component itself.
 */
export function PathMappingSuggestions({
  value,
  onChange,
}: {
  value: string
  onChange: (val: string) => void
}) {
  const { t } = useTranslation('settings')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<PathMappingSuggestions | null>(null)
  const [failed, setFailed] = useState(false)

  const load = async () => {
    setBusy(true)
    setFailed(false)
    try {
      setResult(await getPathMappingSuggestions())
    } catch {
      setResult(null)
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="pt-3 space-y-2" data-testid="path-mapping-suggest">
      <button
        type="button"
        onClick={load}
        disabled={busy}
        data-testid="path-mapping-suggest-button"
        className="flex items-center gap-1.5 rounded-md border border-border bg-page px-3 py-1.5 text-xs font-medium text-secondary"
      >
        {busy ? <Loader2 size={12} className="animate-spin" /> : <Wand2 size={12} />}
        {t('path_mapping.suggest.button')}
      </button>
      {failed && (
        <p className="text-xs text-error" data-testid="path-mapping-suggest-error">
          {t('path_mapping.suggest.failed')}
        </p>
      )}
      {result && result.suggestions.length === 0 && (
        <p className="text-xs text-muted" data-testid="path-mapping-suggest-empty">
          {t(`path_mapping.suggest.reason_${result.reason ?? 'no_matching_folders'}`)}
        </p>
      )}
      {result?.suggestions.map((s) => (
        <div
          key={`${s.evidence.media_server}-${s.mapping}`}
          data-testid="path-mapping-suggestion"
          className="space-y-1 rounded-md border border-border p-2 text-xs text-secondary"
        >
          <div className="flex items-center justify-between gap-2">
            <code className="break-all">{s.mapping}</code>
            <button
              type="button"
              data-testid="path-mapping-suggestion-apply"
              onClick={() => onChange(applySuggestion(value, s.mapping))}
              className="shrink-0 rounded-md border border-accent-dim px-2 py-1 font-medium text-accent"
            >
              {t('path_mapping.suggest.apply')}
            </button>
          </div>
          <div className="break-all font-mono">
            {t('path_mapping.suggest.evidence_arr', { source: s.evidence.source })}: {s.evidence.arr_path}
          </div>
          <div className="break-all font-mono">
            {t('path_mapping.suggest.evidence_server', { server: s.evidence.media_server })}:{' '}
            {s.evidence.media_server_path}
          </div>
          {!s.evidence.local_exists && (
            <div data-testid="path-mapping-suggestion-unverified" className="text-warning">
              {t('path_mapping.suggest.unverified')}
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
