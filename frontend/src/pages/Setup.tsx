import i18n from '@/i18n'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Lock, Unlock, Eye, EyeOff } from 'lucide-react'
import { setupAuth } from '@/api/client'
import { toast } from '@/components/shared/Toast'
import { notifyAuthChanged } from '@/contexts/socketReconnect'

export function SetupPage() {
  const { t: tText } = useTranslation('common')
  const { t } = useTranslation('onboarding')
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  // Set once the backend says this client is outside the local network (#72).
  const [needsToken, setNeedsToken] = useState(false)
  const [setupToken, setSetupToken] = useState('')

  const { mutate: doSetup, isPending } = useMutation({
    mutationFn: setupAuth,
    onSuccess: async () => {
      // Wait for the new status: AuthGuard would otherwise act on the signed-out one.
      await queryClient.invalidateQueries({ queryKey: ['auth-status'], refetchType: 'all' })
      notifyAuthChanged()
      navigate('/')
    },
    onError: async (err: unknown) => {
      const data = (err as { response?: { data?: { error?: string; setup_token_required?: boolean } } })?.response?.data
      if (data?.setup_token_required) {
        setNeedsToken(true)
        toast(t('setup.token_required'), 'error')
        return
      }
      const msg = data?.error ?? i18n.t('common:texts.setup.failed')
      // "Already configured" means auth is already set up (e.g. AUTH_ENABLED=false in env) — just navigate
      if (msg.includes('Already configured')) {
        await queryClient.invalidateQueries({ queryKey: ['auth-status'], refetchType: 'all' })
        notifyAuthChanged()
        navigate('/')
        return
      }
      toast(msg, 'error')
    },
  })

  function handleSetPassword(e: React.FormEvent) {
    e.preventDefault()
    setError('')
    if (password.length < 8) { setError(tText('texts.setup.passwordMustBeAtLeast')); return }
    if (password !== confirm) { setError(tText('texts.setup.passwordsDoNotMatch')); return }
    doSetup({ action: 'set_password', password, ...tokenField() })
  }

  function handleDisable() { doSetup({ action: 'disable', ...tokenField() }) }

  function tokenField() {
    return needsToken && setupToken ? { setup_token: setupToken.trim() } : {}
  }

  const inputStyle = {
    backgroundColor: 'var(--bg-primary)',
    border: '1px solid var(--border)',
    color: 'var(--text-primary)',
    outline: 'none',
  }

  return (
    <div className="flex min-h-screen items-center justify-center" style={{ backgroundColor: 'var(--bg-primary)' }}>
      {/* "narrow" tier — matches Login, see index.css width scale. */}
      <div className="w-full max-w-narrow rounded-xl p-8 shadow-xl" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}>
        <div className="mb-8 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full" style={{ backgroundColor: 'var(--accent-bg)' }}>
            <Lock size={24} style={{ color: 'var(--accent)' }} />
          </div>
          <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>{t('setup.title')}</h1>
          <p className="mt-2 text-sm" style={{ color: 'var(--text-muted)' }}>
            {t('setup.subtitle')}
          </p>
        </div>

        {needsToken && (
          <div className="mb-4">
            <label htmlFor="setup-token" className="mb-1 block text-sm font-medium text-secondary">{t('setup.token_label')}</label>
            <input
              id="setup-token"
              type="text"
              value={setupToken}
              onChange={(e) => setSetupToken(e.target.value)}
              placeholder={t('setup.token_placeholder')}
              className="w-full rounded-lg px-3 py-2 text-sm"
              style={inputStyle}
              autoComplete="off"
            />
            <p className="mt-1 text-xs text-muted">{t('setup.token_help')}</p>
          </div>
        )}

        <form onSubmit={handleSetPassword} className="space-y-4">
          <div>
            <label className="mb-1 block text-sm font-medium" style={{ color: 'var(--text-secondary)' }}>{t('setup.password_label')}</label>
            <div className="relative">
              <input
                type={showPassword ? 'text' : 'password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={t('setup.password_placeholder')}
                className="w-full rounded-lg px-3 py-2 pr-10 text-sm"
                style={inputStyle}
                autoFocus
              />
              <button type="button" onClick={() => setShowPassword((v) => !v)}
                className="absolute right-2 top-1/2 -translate-y-1/2" style={{ color: 'var(--text-muted)' }}
                aria-label={showPassword ? t('setup.hide_password') : t('setup.show_password')}>
                {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
              </button>
            </div>
          </div>
          <div>
            <label className="mb-1 block text-sm font-medium" style={{ color: 'var(--text-secondary)' }}>{t('confirm_password')}</label>
            <input
              type={showPassword ? 'text' : 'password'}
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              placeholder={t('setup.confirm_placeholder')}
              className="w-full rounded-lg px-3 py-2 text-sm"
              style={inputStyle}
            />
          </div>
          {error && <p className="text-sm" style={{ color: 'var(--color-error)' }}>{error}</p>}
          <button type="submit" disabled={isPending || !password}
            className="w-full rounded-lg py-2 text-sm font-semibold transition-opacity disabled:opacity-50"
            style={{ backgroundColor: 'var(--accent)', color: '#fff' }}>
            {isPending ? t('setup.setting_up') : t('setup.set_password_btn')}
          </button>
        </form>

        <div className="mt-4">
          <div className="relative my-4 flex items-center">
            <div className="flex-1" style={{ borderTop: '1px solid var(--border)' }} />
            <span className="mx-3 text-xs" style={{ color: 'var(--text-muted)' }}>{t('setup.or')}</span>
            <div className="flex-1" style={{ borderTop: '1px solid var(--border)' }} />
          </div>
          <button type="button" onClick={handleDisable} disabled={isPending}
            className="flex w-full items-center justify-center gap-2 rounded-lg py-2 text-sm transition-opacity hover:opacity-80 disabled:opacity-50"
            style={{ border: '1px solid var(--border)', color: 'var(--text-secondary)' }}>
            <Unlock size={14} />
            {t('setup.continue_open')}
          </button>
        </div>
      </div>
    </div>
  )
}
