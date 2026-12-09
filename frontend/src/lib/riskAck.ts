/**
 * Server-side risk acknowledgement (backend services/risk_gate.py).
 *
 * The API refuses to switch a destructive setting on unless the request carries
 * `acknowledge_risk: true`. The danger dialog calls `rememberAck(key)` after the checkbox and
 * the confirm button; `updateConfig` then attaches the flag for exactly those keys. A toggle
 * that skips the dialog gets the 409 instead of a silent acknowledgement.
 */
const acknowledged = new Set<string>()

export function rememberAck(key: string): void {
  acknowledged.add(key)
}

/** True when any key of the payload was confirmed in a dialog; those confirmations are used up. */
export function takeAck(values: Record<string, unknown>): boolean {
  let any = false
  for (const key of Object.keys(values)) {
    if (acknowledged.delete(key)) any = true
  }
  return any
}
