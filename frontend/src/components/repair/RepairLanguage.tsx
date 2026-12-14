import { useSearchParams } from 'react-router-dom'

export const DEFAULT_REPAIR_LANGUAGE = 'de'

/**
 * The language filter of the repair tools. It lives in the URL (?lang=) so a tool
 * page keeps it across navigation and reload; an empty value means every language.
 */
export function useRepairLanguage(): readonly [string, (next: string) => void] {
  const [params, setParams] = useSearchParams()
  const language = params.get('lang') ?? DEFAULT_REPAIR_LANGUAGE
  const setLanguage = (next: string) => {
    const copy = new URLSearchParams(params)
    copy.set('lang', next.trim())
    setParams(copy, { replace: true })
  }
  return [language, setLanguage]
}
