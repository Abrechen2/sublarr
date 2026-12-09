import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { DangerToggle } from '../DangerToggle'
import { DANGER_SETTING_KEYS } from '../useDangerConfirm'
import { takeAck } from '@/lib/riskAck'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const get = vi.hoisted(() => vi.fn())
vi.mock('@/api/core', () => ({ api: { get, put: vi.fn(), post: vi.fn() } }))

const NEW_GATES = [
  'auto_process_credit_removal',
  'auto_process_common_fixes',
  'auto_repair_enabled',
  'subtitle_health_auto_fix',
  'auto_sync_after_download',
  'upgrade_quarantine_sidecars',
  'auto_cleanup_after_extract',
  'auto_process_hi_removal',
] as const

describe('DangerToggle for the automations that rewrite sidecars', () => {
  beforeEach(() => {
    get.mockReset()
    get.mockResolvedValue({
      data: {
        examples: [{ label: 'Show.S01E01.en.srt', before: '[door slams]', after: '(line removed)' }],
        scanned: 4,
      },
    })
  })

  it('lists every gated setting', () => {
    for (const key of NEW_GATES) expect(DANGER_SETTING_KEYS).toContain(key)
  })

  it.each(NEW_GATES)('%s: asks with real examples, then switches on and remembers the ack', async (key) => {
    const onChange = vi.fn()
    render(<DangerToggle settingKey={key} checked={false} onChange={onChange} />)
    fireEvent.click(screen.getByRole('switch'))

    expect(onChange).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(await screen.findByText('[door slams]')).toBeInTheDocument()
    expect(get).toHaveBeenCalledWith('/automation/examples', { params: { kind: key, limit: 3 } })

    const confirm = screen.getByText('danger.enable')
    expect(confirm).toBeDisabled()
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(confirm)

    expect(onChange).toHaveBeenCalledWith(true)
    expect(takeAck({ [key]: true })).toBe(true)
    expect(takeAck({ [key]: true })).toBe(false) // used up
  })

  it.each(NEW_GATES)('%s: cancel leaves it off and sends no acknowledgement', (key) => {
    const onChange = vi.fn()
    render(<DangerToggle settingKey={key} checked={false} onChange={onChange} />)
    fireEvent.click(screen.getByRole('switch'))
    fireEvent.click(screen.getByText('danger.cancel'))
    expect(onChange).not.toHaveBeenCalled()
    expect(takeAck({ [key]: true })).toBe(false)
  })

  it.each(NEW_GATES)('%s: switching off never asks', (key) => {
    const onChange = vi.fn()
    render(<DangerToggle settingKey={key} checked onChange={onChange} />)
    fireEvent.click(screen.getByRole('switch'))
    expect(onChange).toHaveBeenCalledWith(false)
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })
})
