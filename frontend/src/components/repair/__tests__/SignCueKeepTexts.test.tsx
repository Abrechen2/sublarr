import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { SignCueKeepTexts } from '../SignCueKeepTexts'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('@/components/shared/Toast', () => ({ toast: vi.fn() }))

const mutate = vi.fn()
vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: { sign_cue_keep_texts: 'Sakai' } }),
  useUpdateConfig: () => ({ mutate }),
}))

describe('SignCueKeepTexts', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows the stored list and saves it when the field loses focus', () => {
    render(<SignCueKeepTexts />)
    const box = screen.getByTestId('sign-cue-keep')
    expect(box).toHaveValue('Sakai')
    fireEvent.change(box, { target: { value: 'Sakai\nItem-Box' } })
    fireEvent.blur(box)
    expect(mutate).toHaveBeenCalledWith({ sign_cue_keep_texts: 'Sakai\nItem-Box' }, expect.anything())
  })

  it('does not save an unchanged list', () => {
    render(<SignCueKeepTexts />)
    fireEvent.blur(screen.getByTestId('sign-cue-keep'))
    expect(mutate).not.toHaveBeenCalled()
  })
})
