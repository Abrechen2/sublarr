import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { InfoTooltip } from '../InfoTooltip'

describe('InfoTooltip', () => {
  it('pins on first click after focus and hover and closes on next click', () => {
    render(<InfoTooltip text="Help" />)
    const trigger = screen.getByRole('button')
    fireEvent.mouseEnter(trigger)
    fireEvent.focus(trigger)
    fireEvent.click(trigger)
    fireEvent.mouseLeave(trigger)
    expect(screen.getByRole('tooltip')).toHaveTextContent('Help')
    fireEvent.click(trigger)
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
  it('dismisses by escape and by tapping outside', () => {
    render(<InfoTooltip text="Help" />)
    const trigger = screen.getByRole('button')
    fireEvent.focus(trigger)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('tooltip')).toBeNull()
    fireEvent.click(trigger)
    fireEvent.pointerDown(document.body)
    expect(screen.queryByRole('tooltip')).toBeNull()
  })
})
