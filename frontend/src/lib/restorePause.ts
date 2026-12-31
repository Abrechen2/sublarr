import { useSyncExternalStore } from 'react'

/**
 * Whether the backend last answered "restore in progress" (HTTP 503, code
 * `restore_paused`). A page loaded during a restore otherwise shows empty
 * values until the next manual reload (#156).
 */
let paused = false
const listeners = new Set<() => void>()

function set(value: boolean) {
  if (paused === value) return
  paused = value
  listeners.forEach((listener) => listener())
}

export const markRestorePaused = () => set(true)
export const clearRestorePaused = () => set(false)

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export function useRestorePaused(): boolean {
  return useSyncExternalStore(subscribe, () => paused)
}
