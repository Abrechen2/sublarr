/** Decides who is held in the setup wizard at /onboarding.
 *
 *  Only a first run qualifies: onboarding not completed, neither Sonarr nor
 *  Radarr connected, and the setup wizard (scheduler profile) not run.
 *  Installs from before the onboarding_completed flag carry only
 *  setup_wizard_completed, so that check keeps them out.
 *
 *  The wizard itself saves Sonarr and the scheduler profile before it is done,
 *  so a first run is remembered in the browser until onboarding completes. */

const PENDING_KEY = 'sublarr_onboarding_pending'

interface OnboardingStatus {
  completed: boolean
  has_sonarr: boolean
  has_radarr: boolean
}

interface SetupStatus {
  wizard_completed: boolean
}

function isPending(): boolean {
  try {
    return localStorage.getItem(PENDING_KEY) !== null
  } catch {
    return false
  }
}

export function markOnboardingPending(): void {
  try {
    localStorage.setItem(PENDING_KEY, '1')
  } catch {
    // Storage blocked: a reload midway then falls back to the server's view.
  }
}

export function clearOnboardingPending(): void {
  try {
    localStorage.removeItem(PENDING_KEY)
  } catch {
    // Nothing was stored.
  }
}

export function isFirstRun(
  onboarding: OnboardingStatus | undefined,
  setup: SetupStatus | undefined,
): boolean {
  if (!onboarding || !setup || onboarding.completed) return false
  if (isPending()) return true
  return !onboarding.has_sonarr && !onboarding.has_radarr && !setup.wizard_completed
}

export function shouldOpenOnboarding(
  onboarding: OnboardingStatus | undefined,
  setup: SetupStatus | undefined,
  pathname: string,
): boolean {
  return pathname !== '/onboarding' && isFirstRun(onboarding, setup)
}
