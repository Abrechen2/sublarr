import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { DuplicateDialogueSettings } from '../DuplicateDialogueSettings'

const confirmThen = vi.fn((apply: () => void) => apply())
vi.mock('@/components/common/useDangerConfirm', () => ({
  useDangerConfirm: () => ({ confirmThen, dialog: null }),
}))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('@/components/settings/FormGroup', () => ({
  FormGroup: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}))

describe('DuplicateDialogueSettings', () => {
  it('saves off and ask without the danger dialog', () => {
    const onChange = vi.fn()
    confirmThen.mockClear()
    render(<DuplicateDialogueSettings mode="off" witnesses={3} onChange={onChange} />)
    fireEvent.change(screen.getByTestId('duplicate-dialogue-mode'), { target: { value: 'ask' } })
    expect(onChange).toHaveBeenCalledWith('duplicate_dialogue_mode', 'ask')
    expect(confirmThen).not.toHaveBeenCalled()
  })

  it('asks through the danger dialog before automatic mode', () => {
    const onChange = vi.fn()
    confirmThen.mockClear()
    render(<DuplicateDialogueSettings mode="ask" witnesses={3} onChange={onChange} />)
    fireEvent.change(screen.getByTestId('duplicate-dialogue-mode'), { target: { value: 'auto' } })
    expect(confirmThen).toHaveBeenCalledTimes(1)
    expect(onChange).toHaveBeenCalledWith('duplicate_dialogue_mode', 'auto')
  })

  it('keeps the witness number between 1 and 5 and locks it while off', () => {
    const onChange = vi.fn()
    const { rerender } = render(<DuplicateDialogueSettings mode="ask" witnesses={3} onChange={onChange} />)
    const input = screen.getByTestId('duplicate-dialogue-witnesses') as HTMLInputElement
    fireEvent.change(input, { target: { value: '6' } })
    fireEvent.change(input, { target: { value: '0' } })
    expect(onChange).not.toHaveBeenCalled()
    fireEvent.change(input, { target: { value: '4' } })
    expect(onChange).toHaveBeenCalledWith('duplicate_dialogue_min_witnesses', 4)
    rerender(<DuplicateDialogueSettings mode="off" witnesses={3} onChange={onChange} />)
    expect((screen.getByTestId('duplicate-dialogue-witnesses') as HTMLInputElement).disabled).toBe(true)
  })
})
