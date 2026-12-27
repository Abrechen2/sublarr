/** Name of a subtitle language in the UI language; `fallback` when Intl has none. */
export function languageName(code: string, uiLanguage: string, fallback: string = code): string {
  try {
    return new Intl.DisplayNames([uiLanguage], { type: 'language', fallback: 'none' }).of(code) ?? fallback
  } catch {
    return fallback
  }
}
