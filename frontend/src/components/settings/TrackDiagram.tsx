import { useTranslation } from 'react-i18next'
import { ArrowRight } from 'lucide-react'

/** One chip in the picture: a track inside the video or a file next to it. */
export interface DiagramChip {
  readonly label: string
  readonly tone: 'audio' | 'sub' | 'file' | 'backup'
  /** new = just created, removed = gone afterwards, unused = ignored on purpose. */
  readonly state?: 'new' | 'removed' | 'unused'
}

export interface DiagramState {
  readonly video: readonly DiagramChip[]
  readonly files: readonly DiagramChip[]
}

const TONE: Record<DiagramChip['tone'], string> = {
  audio: 'var(--cat-translation)',
  sub: 'var(--accent)',
  file: 'var(--cat-download)',
  backup: 'var(--cat-delete)',
}

/** The words inside a chip label; track and file names stay as they are. */
const CHIP_WORDS: ReadonlyArray<readonly [string, string]> = [
  ['Video-Backup (Trash)', 'videoBackup'],
  ['Searching again (Wanted)', 'searchingAgain'],
  ['dialogue of E03', 'dialogueOfE03'],
  ['same dialogue', 'sameDialogue'],
]

function Chip({ chip }: { readonly chip: DiagramChip }) {
  const { t } = useTranslation('settings')
  const label = CHIP_WORDS.reduce(
    (text, [english, key]) => text.replace(english, () => t(`explainers.chip.${key}`, english)),
    chip.label,
  )
  const color = TONE[chip.tone]
  const gone = chip.state === 'removed'
  return (
    <span
      data-state={chip.state ?? 'keep'}
      className="inline-flex items-center text-[11px] font-medium px-2 py-0.5 rounded"
      style={{
        color: gone ? 'var(--text-muted)' : color,
        backgroundColor: `color-mix(in srgb, ${color} ${gone ? 6 : 14}%, transparent)`,
        border: `1px ${chip.state === 'new' ? 'solid' : 'dashed'} color-mix(in srgb, ${color} 55%, transparent)`,
        textDecoration: gone ? 'line-through' : undefined,
        opacity: chip.state === 'unused' ? 0.55 : 1,
      }}
    >
      {label}
    </span>
  )
}

function Panel({ title, state }: { readonly title: string; readonly state: DiagramState }) {
  const { t } = useTranslation('settings')
  return (
    <div className="flex-1 min-w-[150px] flex flex-col gap-1.5">
      <span className="text-[10px] font-bold uppercase tracking-wider text-[var(--text-muted)]">{title}</span>
      <div className="rounded-md border border-[var(--border)] bg-[var(--bg-elevated)] p-2 flex flex-col gap-1.5">
        <span className="text-[10px] text-[var(--text-muted)]">{t('explainers.video_file', 'Video file')}</span>
        <div className="flex flex-wrap gap-1">
          {state.video.map((c) => (
            <Chip key={c.label} chip={c} />
          ))}
        </div>
      </div>
      <div className="rounded-md border border-dashed border-[var(--border)] p-2 flex flex-col gap-1.5 min-h-[52px]">
        <span className="text-[10px] text-[var(--text-muted)]">{t('explainers.folder', 'Same folder')}</span>
        <div className="flex flex-wrap gap-1">
          {state.files.length === 0 ? (
            <span className="text-[11px] text-[var(--text-muted)]">—</span>
          ) : (
            state.files.map((c) => <Chip key={c.label} chip={c} />)
          )}
        </div>
      </div>
    </div>
  )
}

/** Before/after picture of a video with its tracks and the files beside it. */
export function TrackDiagram({
  before,
  after,
}: {
  readonly before: DiagramState
  readonly after: DiagramState
}) {
  const { t } = useTranslation('settings')
  return (
    <div className="flex items-stretch gap-2" data-testid="track-diagram">
      <Panel title={t('explainers.before', 'Before')} state={before} />
      <div className="flex items-center text-[var(--accent)]" aria-hidden="true">
        <ArrowRight size={18} />
      </div>
      <Panel title={t('explainers.after', 'After')} state={after} />
    </div>
  )
}
