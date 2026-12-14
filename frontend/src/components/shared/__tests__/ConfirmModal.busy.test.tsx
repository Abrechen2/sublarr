import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { ConfirmModal } from '../ConfirmModal'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string) => (k === 'ui.cancel' ? 'Abbrechen' : k) }),
}))

describe('ConfirmModal', () => {
  it('takes the cancel label from the translations', () => {
    render(<ConfirmModal open title="t" message="m" onConfirm={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Abbrechen' })).toBeInTheDocument()
    expect(screen.queryByText('Cancel')).toBeNull()
  })

  it('stays inert while a request is under way', () => {
    const onConfirm = vi.fn()
    const onCancel = vi.fn()
    render(<ConfirmModal open busy title="t" message="m" confirmLabel="Go" onConfirm={onConfirm} onCancel={onCancel} />)
    fireEvent.click(screen.getByRole('button', { name: 'Go' }))
    fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }))
    expect(onConfirm).not.toHaveBeenCalled()
    expect(onCancel).not.toHaveBeenCalled()
  })
})
