import { useId, useState } from 'react'
import { Loader2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

export type HookFormData = {
  name: string
  event_name: string
  script_path: string
  timeout_seconds: number
}

export function HookFormModal({
  initialData,
  eventNames,
  onSave,
  onCancel,
  isPending,
}: {
  initialData: HookFormData | null
  eventNames: string[]
  onSave: (data: HookFormData) => void
  onCancel: () => void
  isPending: boolean
}) {
  const { t } = useTranslation('settings')
  const { t: tc } = useTranslation('common')
  const id = useId()
  const [form, setForm] = useState<HookFormData>(
    initialData ?? {
      name: '',
      event_name: eventNames[0] ?? '',
      script_path: '',
      timeout_seconds: 30,
    }
  )

  const update = (field: keyof HookFormData, value: string | number) =>
    setForm((prev) => ({ ...prev, [field]: value }))

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60"
      role="dialog"
      aria-labelledby={`${id}-title`}
      aria-modal="true"
    >
      <div className="w-full max-w-md mx-4 rounded-xl p-5 space-y-4 bg-surface border border-border">
        <div className="flex items-center justify-between">
          <h3 id={`${id}-title`} className="font-semibold text-sm text-foreground">
            {initialData ? t('system_hooks_page.edit_hook') : t('system_hooks_page.new_hook')}
          </h3>
          <button
            type="button"
            aria-label={tc('ui.close')}
            onClick={onCancel}
            className="text-muted"
          >
            <X size={14} />
          </button>
        </div>

        <div className="space-y-3">
          <div>
            <label htmlFor={`${id}-name`} className="text-xs font-medium text-muted">
              {t('system_hooks_page.form.name')}
            </label>
            <input
              id={`${id}-name`}
              type="text"
              value={form.name}
              onChange={(e) => update('name', e.target.value)}
              className="w-full mt-1 px-3 py-2 rounded text-sm bg-page border border-border text-foreground"
              data-testid="hook-form-name"
            />
          </div>
          <div>
            <label htmlFor={`${id}-event`} className="text-xs font-medium text-muted">
              {t('system_hooks_page.form.event')}
            </label>
            <select
              id={`${id}-event`}
              value={form.event_name}
              onChange={(e) => update('event_name', e.target.value)}
              className="w-full mt-1 px-3 py-2 rounded text-sm bg-page border border-border text-foreground"
              data-testid="hook-form-event"
            >
              {eventNames.map((e) => (
                <option key={e} value={e}>
                  {e}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-script_path`} className="text-xs font-medium text-muted">
              {t('system_hooks_page.form.script_path')}
            </label>
            <input
              id={`${id}-script_path`}
              type="text"
              value={form.script_path}
              onChange={(e) => update('script_path', e.target.value)}
              className="w-full mt-1 px-3 py-2 rounded text-sm bg-page border border-border text-foreground font-mono"
              data-testid="hook-form-script-path"
            />
          </div>
        </div>

        <div className="flex gap-2 justify-end pt-1">
          <button className="btn-secondary text-sm" onClick={onCancel}>
            {tc('actions.cancel')}
          </button>
          <button
            className="btn-primary text-sm bg-accent text-white border-0 rounded-md py-1.5 px-3.5 cursor-pointer"
            onClick={() => onSave(form)}
            disabled={isPending || !form.name.trim() || !form.script_path.trim()}
          >
            {isPending ? <Loader2 size={14} className="animate-spin inline mr-1" /> : null}
            {t('system_hooks_page.save')}
          </button>
        </div>
      </div>
    </div>
  )
}
