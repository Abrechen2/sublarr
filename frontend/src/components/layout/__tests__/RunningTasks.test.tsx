import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { useRunningTasks } from '@/hooks/useRunningTasks'
import { RunningTasks } from '../RunningTasks'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, o?: { count?: number; defaultValue?: string }) =>
      o?.count === undefined ? key.replace('running_tasks.', '') : `+${o.count}`,
  }),
}))

vi.mock('@/hooks/useRunningTasks', () => ({ useRunningTasks: vi.fn() }))

const task = (id: string, extra = {}) => ({
  id,
  done: null,
  total: null,
  started_at: null,
  dry_run: false,
  ...extra,
})

function renderWith(tasks: ReturnType<typeof task>[]) {
  vi.mocked(useRunningTasks).mockReturnValue({ data: { tasks } } as never)
  return render(
    <MemoryRouter>
      <RunningTasks />
    </MemoryRouter>,
  )
}

describe('RunningTasks', () => {
  it('renders nothing while nothing runs', () => {
    const { container } = renderWith([])
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the first run with its progress and how many more there are', () => {
    renderWith([task('stream_sweep', { done: 3, total: 10 }), task('cleanup')])
    const button = screen.getByRole('button')
    expect(button).toHaveTextContent('task.stream_sweep')
    expect(button).toHaveTextContent('3/10')
    expect(button).toHaveTextContent('+1')
  })

  it('lists every run with a link to where it is managed', () => {
    renderWith([task('audio_cleanup', { dry_run: true }), task('subtitle_automation')])
    fireEvent.click(screen.getByRole('button'))
    const links = screen.getAllByRole('link')
    expect(links.map((l) => l.getAttribute('href'))).toEqual([
      '/repair/audio-cleanup',
      '/settings/system/scheduler',
    ])
    expect(links[0]).toHaveTextContent('dry_run')
  })
})
