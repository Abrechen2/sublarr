/**
 * A fresh install lands in the setup wizard and stays there until it is done.
 *
 * Existing installs must never be pushed into it: most of them predate the
 * onboarding_completed flag and only carry setup_wizard_completed, or have
 * Sonarr / Radarr connected.
 */
import { beforeEach, describe, expect, it } from 'vitest'
import {
  clearOnboardingPending,
  isFirstRun,
  markOnboardingPending,
  shouldOpenOnboarding,
} from '../onboardingRedirect'

const FRESH = { completed: false, has_sonarr: false, has_radarr: false }
const SETUP_OPEN = { wizard_completed: false }

describe('shouldOpenOnboarding', () => {
  beforeEach(() => localStorage.clear())

  it('opens the wizard for a fresh install from any route, every time', () => {
    for (const path of ['/', '/library', '/settings/general']) {
      expect(shouldOpenOnboarding(FRESH, SETUP_OPEN, path)).toBe(true)
      expect(shouldOpenOnboarding(FRESH, SETUP_OPEN, path)).toBe(true)
    }
  })

  it('does not redirect the wizard onto itself', () => {
    expect(shouldOpenOnboarding(FRESH, SETUP_OPEN, '/onboarding')).toBe(false)
  })

  it('waits until both statuses are known', () => {
    expect(shouldOpenOnboarding(undefined, SETUP_OPEN, '/')).toBe(false)
    expect(shouldOpenOnboarding(FRESH, undefined, '/')).toBe(false)
  })

  it('leaves a completed onboarding alone', () => {
    expect(shouldOpenOnboarding({ ...FRESH, completed: true }, SETUP_OPEN, '/')).toBe(false)
  })

  it('leaves an install with Sonarr or Radarr alone', () => {
    expect(shouldOpenOnboarding({ ...FRESH, has_sonarr: true }, SETUP_OPEN, '/')).toBe(false)
    expect(shouldOpenOnboarding({ ...FRESH, has_radarr: true }, SETUP_OPEN, '/')).toBe(false)
  })

  it('leaves an install whose setup wizard already ran alone', () => {
    expect(shouldOpenOnboarding(FRESH, { wizard_completed: true }, '/')).toBe(false)
  })

  it('keeps a started first run going after the wizard saved Sonarr and the profile', () => {
    markOnboardingPending()
    const midway = { ...FRESH, has_sonarr: true }

    expect(isFirstRun(midway, { wizard_completed: true })).toBe(true)
    expect(isFirstRun({ ...midway, completed: true }, { wizard_completed: true })).toBe(false)

    clearOnboardingPending()
    expect(isFirstRun(midway, { wizard_completed: true })).toBe(false)
  })
})
