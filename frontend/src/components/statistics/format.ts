/** Small formatters and mappings shared by the statistics sections. */
import { ACTION_CATEGORIES, type ActionCategory } from '@/lib/actionCategories'

/** A group name from the API as a category; anything unknown is "other". */
export function asCategory(group: string): ActionCategory {
  return (ACTION_CATEGORIES as readonly string[]).includes(group) ? (group as ActionCategory) : 'other'
}

/** A duration in milliseconds, short: "250 ms", "2.5 s", "1 min 5 s", "1 h 2 min". */
export function fmtMs(ms: number): string {
  if (ms < 1000) return `${ms} ms`
  const s = ms / 1000
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m} min ${Math.round(s % 60)} s` : `${Math.floor(m / 60)} h ${m % 60} min`
}
