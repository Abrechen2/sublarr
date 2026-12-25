import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useRunningTasks, type RunningTask } from '@/hooks/useRunningTasks'

/** Where a run is managed; anything not listed is a scheduler job. */
export const TASK_PATHS: Record<string, string> = {
  stream_sweep: '/repair/stream-sweep',
  audio_cleanup: '/repair/audio-cleanup',
  subtitle_repair: '/repair/damaged',
  duplicate_dialogue: '/repair/duplicate-dialogue',
  language_agreement: '/repair/language-agreement',
  sign_cues: '/repair/sign-cues',
  batch_search: '/wanted',
  batch_extract: '/wanted',
  batch_probe: '/wanted',
  series_extract: '/library',
  mt_approval: '/wanted',
  batch_translate: '/settings/translation/queue',
  translation: '/settings/translation/queue',
  whisper: '/settings/translation/queue',
  dedup_scan: '/settings/cleanup',
  orphan_scan: '/settings/cleanup',
  action_undo: '/activity?tab=history',
}
export const SCHEDULER_PATH = '/settings/system/scheduler'

const progressOf = (task: RunningTask) =>
  task.total ? `${task.done ?? 0}/${task.total}` : ''

/** Status-bar entry for every background run that is active right now. */
export function RunningTasks() {
  const { t } = useTranslation('common')
  const { data, isError } = useRunningTasks()
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    function handleClick(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    return () => document.removeEventListener('mousedown', handleClick)
  }, [open])

  const tasks = data?.tasks ?? []
  if (isError || tasks.length === 0) return null

  const nameOf = (task: RunningTask) => t(`running_tasks.task.${task.id}`, { defaultValue: task.id })

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        data-testid="status-bar-running"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1 cursor-pointer"
        style={{ background: 'none', border: 'none', padding: 0, font: 'inherit', color: 'inherit' }}
      >
        <span
          className="w-1.5 h-1.5 rounded-full"
          style={{
            backgroundColor: 'var(--accent)',
            animation: 'dotGlow 1.5s ease-in-out infinite',
          }}
        />
        <span>{nameOf(tasks[0])}</span>
        <span>{progressOf(tasks[0])}</span>
        {tasks.length > 1 && <span>{t('running_tasks.more', { count: tasks.length - 1 })}</span>}
      </button>

      {open && (
        <ul
          className="absolute bottom-full mb-2 right-16 rounded shadow-lg"
          style={{
            backgroundColor: 'var(--bg-elevated)',
            border: '1px solid var(--border)',
            padding: '6px 0',
            minWidth: 260,
            fontSize: 11,
            fontFamily: 'var(--font-sans)',
            color: 'var(--text-primary)',
            whiteSpace: 'nowrap',
          }}
        >
          {tasks.map((task) => (
            <li key={task.id}>
              <Link
                to={TASK_PATHS[task.id] ?? SCHEDULER_PATH}
                onClick={() => setOpen(false)}
                className="flex justify-between gap-4"
                style={{ padding: '4px 10px', color: 'inherit', textDecoration: 'none' }}
              >
                <span>
                  {nameOf(task)}
                  {task.dry_run && ` (${t('running_tasks.dry_run')})`}
                </span>
                <span style={{ color: 'var(--text-muted)' }}>{progressOf(task)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
