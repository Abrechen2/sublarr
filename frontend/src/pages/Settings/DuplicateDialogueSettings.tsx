/**
 * Mode and quorum of the duplicate-dialogue audit: off / ask / auto, and how many
 * independent witnesses must call a subtitle file foreign before "auto" moves it.
 * Only "auto" is risky, so only that choice goes through the danger dialog.
 */
import { useTranslation } from 'react-i18next'
import { FormGroup } from '@/components/settings/FormGroup'
import { useDangerConfirm } from '@/components/common/useDangerConfirm'

export type DuplicateMode = 'off' | 'ask' | 'auto'
const MODES: readonly DuplicateMode[] = ['off', 'ask', 'auto']
const MIN_WITNESSES = 1
const MAX_WITNESSES = 5
const DEFAULT_WITNESSES = 3

interface Props {
  mode: DuplicateMode
  witnesses: number
  onChange: (key: 'duplicate_dialogue_mode' | 'duplicate_dialogue_min_witnesses', value: string | number) => void
}

export function DuplicateDialogueSettings({ mode, witnesses, onChange }: Props) {
  const { t } = useTranslation('settings')
  const { confirmThen, dialog } = useDangerConfirm('duplicate_dialogue_mode')
  const pick = (next: DuplicateMode) =>
    next === 'auto' ? confirmThen(() => onChange('duplicate_dialogue_mode', next)) : onChange('duplicate_dialogue_mode', next)

  return (
    <>
      <FormGroup
        labelMaxWidth={620}
        label={t('subtitle_automation_page.duplicates.mode_label')}
        hint={t(`subtitle_automation_page.duplicates.mode_help_${mode}`)}
      >
        <select
          data-testid="duplicate-dialogue-mode"
          className="bg-surface text-foreground border border-border rounded-md px-2 py-1 text-sm"
          value={mode}
          onChange={(e) => pick(e.target.value as DuplicateMode)}
        >
          {MODES.map((m) => (
            <option key={m} value={m}>
              {t(`subtitle_automation_page.duplicates.mode_${m}`)}
            </option>
          ))}
        </select>
      </FormGroup>
      <FormGroup
        labelMaxWidth={620}
        label={t('subtitle_automation_page.duplicates.witnesses_label')}
        hint={t('subtitle_automation_page.duplicates.witnesses_help')}
      >
        <input
          type="number"
          data-testid="duplicate-dialogue-witnesses"
          min={MIN_WITNESSES}
          max={MAX_WITNESSES}
          className="w-20 bg-surface text-foreground border border-border rounded-md px-2 py-1 text-sm"
          value={witnesses || DEFAULT_WITNESSES}
          disabled={mode === 'off'}
          onChange={(e) => {
            const n = Math.round(Number(e.target.value))
            if (n >= MIN_WITNESSES && n <= MAX_WITNESSES) onChange('duplicate_dialogue_min_witnesses', n)
          }}
        />
      </FormGroup>
      <p className="m-0 mt-2 text-[12px] leading-relaxed text-[var(--text-muted)]" data-testid="duplicate-dialogue-stages">
        {t('subtitle_automation_page.duplicates.stages')}
      </p>
      {dialog}
    </>
  )
}
