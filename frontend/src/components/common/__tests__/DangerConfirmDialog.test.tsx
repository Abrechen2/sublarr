import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { DangerConfirmDialog, type DangerExample } from '../DangerConfirmDialog'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))

const EXAMPLES: DangerExample[] = [
  { label: 'Show S01E01.mkv', before: '3 audio tracks (ja, ro, ru)', after: '1 audio track (ja)' },
]

function setup(extra: Partial<React.ComponentProps<typeof DangerConfirmDialog>> = {}) {
  const onConfirm = vi.fn()
  const onCancel = vi.fn()
  render(
    <DangerConfirmDialog
      open
      title="Remove audio?"
      what="Removes tracks"
      confirmLabel="Do it"
      examples={EXAMPLES}
      onConfirm={onConfirm}
      onCancel={onCancel}
      {...extra}
    />,
  )
  return { onConfirm, onCancel }
}

describe('DangerConfirmDialog', () => {
  it('shows the red warning as an alertdialog with the examples', () => {
    setup()
    expect(screen.getByRole('alertdialog')).toBeTruthy()
    expect(screen.getByText('danger.warning')).toBeTruthy()
    expect(screen.getByText('Show S01E01.mkv')).toBeTruthy()
    expect(screen.getByText('1 audio track (ja)')).toBeTruthy()
  })

  it('keeps the confirm button disabled until the checkbox is ticked', () => {
    const { onConfirm } = setup()
    const button = screen.getByText('Do it') as HTMLButtonElement
    expect(button.disabled).toBe(true)
    fireEvent.click(button)
    expect(onConfirm).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(button.disabled).toBe(false)
    fireEvent.click(button)
    expect(onConfirm).toHaveBeenCalledTimes(1)
  })

  it('cancels with the button and with Esc without confirming', () => {
    const { onConfirm, onCancel } = setup()
    fireEvent.click(screen.getByText('danger.cancel'))
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' })
    expect(onCancel).toHaveBeenCalledTimes(2)
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('shows the empty hint when there is no example', () => {
    setup({ examples: [] })
    expect(screen.getByText('danger.examples_empty')).toBeTruthy()
  })

  it('loads examples while open and shows the loading state first', async () => {
    const loadExamples = vi.fn().mockResolvedValue(EXAMPLES)
    setup({ examples: undefined, loadExamples })
    expect(screen.getByText('danger.examples_loading')).toBeTruthy()
    await waitFor(() => expect(screen.getByText('Show S01E01.mkv')).toBeTruthy())
    expect(loadExamples).toHaveBeenCalledTimes(1)
  })

  it('says so when the examples fail to load', async () => {
    setup({ examples: undefined, loadExamples: vi.fn().mockRejectedValue(new Error('x')) })
    await waitFor(() => expect(screen.getByText('danger.examples_failed')).toBeTruthy())
  })

  it('renders nothing while closed', () => {
    setup({ open: false })
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })
})
