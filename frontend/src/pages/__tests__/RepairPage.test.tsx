import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { RepairPage } from '../RepairPage'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}))
vi.mock('@/components/layout/PageHeader', () => ({
  PageHeader: ({ title }: { title: string }) => <h1>{title}</h1>,
}))
vi.mock('@/components/repair/SubtitleRepairPanel', () => ({
  SubtitleRepairPanel: () => <div data-testid="panel" />,
}))

describe('RepairPage', () => {
  it('says that the tools work on the existing library and links to the automation switches', () => {
    render(
      <MemoryRouter>
        <RepairPage />
      </MemoryRouter>,
    )
    expect(screen.getByText('repair_page.page_title')).toBeInTheDocument()
    expect(screen.getByText('repair_page.scope_text')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'repair_page.scope_link' })).toHaveAttribute(
      'href',
      '/settings/automation/subtitle',
    )
    expect(screen.getByTestId('repair-warning')).toBeInTheDocument()
    expect(screen.getByTestId('panel')).toBeInTheDocument()
  })
})
