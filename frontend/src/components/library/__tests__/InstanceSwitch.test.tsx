import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { InstanceSwitch } from '../InstanceSwitch'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key.split('.').pop() ?? key }),
}))

let mockInstances: { sonarr: string[]; radarr: string[]; default: Record<string, string | null> } | undefined

vi.mock('@/hooks/useApi', () => ({
  useInstances: () => ({ data: mockInstances }),
}))

describe('InstanceSwitch', () => {
  beforeEach(() => {
    mockInstances = undefined
  })

  it('renders nothing while the instances are unknown', () => {
    const { container } = render(<InstanceSwitch kind="sonarr" value={null} onChange={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing for a single instance', () => {
    mockInstances = { sonarr: ['Sonarr'], radarr: ['Radarr'], default: { sonarr: 'Sonarr', radarr: 'Radarr' } }
    const { container } = render(<InstanceSwitch kind="sonarr" value={null} onChange={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('only shows the kind that has several instances', () => {
    mockInstances = {
      sonarr: ['Sonarr 1', 'Sonarr 4K'],
      radarr: ['Radarr'],
      default: { sonarr: 'Sonarr 1', radarr: 'Radarr' },
    }
    render(
      <>
        <InstanceSwitch kind="sonarr" value={null} onChange={vi.fn()} />
        <InstanceSwitch kind="radarr" value={null} onChange={vi.fn()} />
      </>,
    )
    expect(screen.getAllByRole('combobox')).toHaveLength(1)
    expect(screen.getByRole('option', { name: 'Sonarr 4K' })).toBeInTheDocument()
  })

  it('selects the default instance when none is chosen', () => {
    mockInstances = { sonarr: ['Sonarr 1', 'Sonarr 4K'], radarr: [], default: { sonarr: 'Sonarr 1', radarr: null } }
    render(<InstanceSwitch kind="sonarr" value={null} onChange={vi.fn()} />)
    expect(screen.getByRole('combobox')).toHaveValue('Sonarr 1')
  })

  it('reports the chosen instance, and null for the default one', () => {
    mockInstances = { sonarr: ['Sonarr 1', 'Sonarr 4K'], radarr: [], default: { sonarr: 'Sonarr 1', radarr: null } }
    const onChange = vi.fn()
    render(<InstanceSwitch kind="sonarr" value="Sonarr 4K" onChange={onChange} />)
    const select = screen.getByRole('combobox')
    expect(select).toHaveValue('Sonarr 4K')
    fireEvent.change(select, { target: { value: 'Sonarr 1' } })
    expect(onChange).toHaveBeenLastCalledWith(null)
    fireEvent.change(select, { target: { value: 'Sonarr 4K' } })
    expect(onChange).toHaveBeenLastCalledWith('Sonarr 4K')
  })
})
