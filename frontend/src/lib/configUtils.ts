/** Helpers for safely reading typed values from an opaque config object. */

export function strVal(config: unknown, key: string, fallback = ''): string {
  if (!config || typeof config !== 'object') return fallback
  const v = (config as Record<string, unknown>)[key]
  return v !== undefined && v !== null ? String(v) : fallback
}

export function numVal(config: unknown, key: string, fallback = 0): number {
  if (!config || typeof config !== 'object') return fallback
  const v = (config as Record<string, unknown>)[key]
  if (v === undefined || v === null) return fallback
  const n = Number(v)
  return isNaN(n) ? fallback : n
}

export function boolVal(config: unknown, key: string, fallback = false): boolean {
  if (!config || typeof config !== 'object') return fallback
  const v = (config as Record<string, unknown>)[key]
  if (v === undefined || v === null) return fallback
  return v === true || v === 'true' || v === 1
}

/**
 * A list setting as an array of codes. The generic config writer stores a list as
 * its Python repr (``"['ja', 'en']"``), so accept that, a JSON array and a plain
 * comma-separated string as well as a real array.
 */
export function listVal(config: unknown, key: string, fallback: string[] = []): string[] {
  if (!config || typeof config !== 'object') return fallback
  const v = (config as Record<string, unknown>)[key]
  if (v === undefined || v === null) return fallback
  const clean = (items: unknown[]) => items.map((x) => String(x).trim()).filter((x) => x !== '')
  if (Array.isArray(v)) return clean(v)
  if (typeof v !== 'string') return fallback
  const text = v.trim()
  if (text === '') return []
  if (text.startsWith('[')) {
    try {
      const parsed: unknown = JSON.parse(text.replace(/'/g, '"'))
      if (Array.isArray(parsed)) return clean(parsed)
    } catch {
      /* fall through to the comma split */
    }
  }
  return clean(text.replace(/[[\]'"]/g, '').split(','))
}
