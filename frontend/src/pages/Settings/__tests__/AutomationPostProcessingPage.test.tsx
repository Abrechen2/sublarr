/**
 * The translation source-language list is editable on the post-processing page.
 * Order is the preference order, and a list that came back from the API as a
 * string (the generic writer stores a list's repr) still renders as chips.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent, within } from '@testing-library/react'
import { AutomationPostProcessingPage } from '../AutomationPostProcessingPage'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (_key: string, second?: string | { defaultValue?: string }) =>
      typeof second === 'string' ? second : (second?.defaultValue ?? _key),
  }),
}))

vi.mock('react-router-dom', () => ({
  Link: ({ to, children, ...rest }: { to: string; children: React.ReactNode }) => (
    <a href={to} {...rest}>{children}</a>
  ),
  useNavigate: () => vi.fn(),
  useLocation: () => ({ pathname: '/settings/automation/post-processing' }),
}))

const updateMutate = vi.fn()
let mockConfig: Record<string, unknown> = {}

vi.mock('@/hooks/useApi', () => ({
  useConfig: () => ({ data: mockConfig, isLoading: false }),
  useUpdateConfig: () => ({ mutate: updateMutate, isPending: false }),
}))

function group() {
  return screen.getByTestId('form-group-auto-translate-source-languages')
}

describe('AutomationPostProcessingPage — translation source languages', () => {
  beforeEach(() => {
    updateMutate.mockReset()
    mockConfig = { auto_translate_source_languages: ['en', 'ja', 'ru'] }
  })

  it('shows the configured languages in their order', () => {
    render(<AutomationPostProcessingPage />)
    const chips = within(group()).getAllByText(/^(en|ja|ru)$/)
    expect(chips.map((c) => c.textContent)).toEqual(['en', 'ja', 'ru'])
  })

  it('saves the list with a language added at the end', () => {
    render(<AutomationPostProcessingPage />)
    const input = within(group()).getByRole('textbox')
    fireEvent.change(input, { target: { value: 'ar' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(updateMutate).toHaveBeenCalledWith({
      auto_translate_source_languages: ['en', 'ja', 'ru', 'ar'],
    })
  })

  it('saves the list without a removed language', () => {
    render(<AutomationPostProcessingPage />)
    const chip = within(group()).getByText('ja')
    fireEvent.click(chip.querySelector('button') as HTMLButtonElement)
    expect(updateMutate).toHaveBeenCalledWith({
      auto_translate_source_languages: ['en', 'ru'],
    })
  })

  it('reads a list that came back as its Python repr', () => {
    mockConfig = { auto_translate_source_languages: "['ja', 'en']" }
    render(<AutomationPostProcessingPage />)
    const chips = within(group()).getAllByText(/^(en|ja)$/)
    expect(chips.map((c) => c.textContent)).toEqual(['ja', 'en'])
  })
})
