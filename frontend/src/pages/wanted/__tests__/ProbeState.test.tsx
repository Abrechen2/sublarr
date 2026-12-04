import { describe, it, expect, vi, beforeAll } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import i18n from '@/i18n'
import { ProbeStateChip } from '../ProbeStateChip'
import { ProbeStateFilter } from '../ProbeStateFilter'

beforeAll(async () => {
  await i18n.changeLanguage('en')
})

describe('ProbeStateChip', () => {
  it('renders nothing for an unclassified row', () => {
    const { container } = render(<ProbeStateChip state={null} reason={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the state label for a verified gap', () => {
    render(<ProbeStateChip state="verified" reason="" />)
    expect(screen.getByText('Verified gap')).toBeInTheDocument()
  })

  it('shows the reason next to "could not analyze"', () => {
    render(<ProbeStateChip state="unanalyzable" reason="unsupported_container" />)
    expect(screen.getByText(/Could not analyze/)).toBeInTheDocument()
    expect(screen.getByText(/Unsupported container/)).toBeInTheDocument()
  })

  it('falls back to the raw reason code when it is unknown', () => {
    render(<ProbeStateChip state="unanalyzable" reason="weird_new_code" />)
    expect(screen.getByText(/weird_new_code/)).toBeInTheDocument()
  })
})

describe('ProbeStateFilter', () => {
  const counts = { verified: 5, analyzing: 2, unanalyzable: 7, unclassified: 11 }

  it('shows a count per state', () => {
    render(<ProbeStateFilter counts={counts} active={undefined} onChange={vi.fn()} />)
    expect(screen.getByRole('button', { name: /Verified gap.*5/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Analyzing.*2/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Could not analyze.*7/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Unclassified.*11/ })).toBeInTheDocument()
  })

  it('selects a state and clears it again on a second click', () => {
    const onChange = vi.fn()
    const { rerender } = render(
      <ProbeStateFilter counts={counts} active={undefined} onChange={onChange} />,
    )
    fireEvent.click(screen.getByRole('button', { name: /Could not analyze/ }))
    expect(onChange).toHaveBeenLastCalledWith('unanalyzable')
    rerender(<ProbeStateFilter counts={counts} active="unanalyzable" onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: /Could not analyze/ }))
    expect(onChange).toHaveBeenLastCalledWith(undefined)
  })
})
