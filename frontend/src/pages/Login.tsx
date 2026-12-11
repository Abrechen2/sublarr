import { useState } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Lock, Eye, EyeOff } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { getAuthStatus, login } from '@/api/client'
import { toast } from '@/components/shared/Toast'
import { notifyAuthChanged } from '@/contexts/socketReconnect'

export function LoginPage() {
  const { t } = useTranslation('common')
  const navigate = useNavigate()
  const location = useLocation()
  const queryClient = useQueryClient()
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const from = (location.state as { from?: string })?.from ?? '/'
  // UI auth off yet still sent here: this client is outside the local network,
  // where signing in without a password is refused (#70).
  const { data: auth } = useQuery({ queryKey: ['auth-status'], queryFn: getAuthStatus, staleTime: 60_000 })
  const localOnly = auth?.enabled === false && auth?.configured === true

  const { mutate: doLogin, isPending, isError } = useMutation({
    mutationFn: () => login(password),
    onSuccess: async () => {
      // Wait for the new status: AuthGuard would otherwise act on the signed-out one.
      await queryClient.invalidateQueries({ queryKey: ['auth-status'], refetchType: 'all' })
      notifyAuthChanged()
      navigate(from, { replace: true })
    },
    onError: () => toast(t('login.invalid_password'), 'error'),
  })

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (password) doLogin()
  }

  return (
    <div className="flex min-h-screen items-center justify-center" style={{ backgroundColor: 'var(--bg-primary)' }}>
      {/* "narrow" tier — auth cards stay deliberately small and centred.
          Same token as Setup so the two first-contact screens match. */}
      <div className="w-full max-w-narrow rounded-xl p-8 shadow-xl" style={{ backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }}>
        <div className="mb-8 text-center">
          <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-full" style={{ backgroundColor: 'var(--accent-bg)' }}>
            <Lock size={24} style={{ color: 'var(--accent)' }} />
          </div>
          <h1 className="text-2xl font-bold" style={{ color: 'var(--text-primary)' }}>Sublarr</h1>
          <p className="mt-1 text-sm" style={{ color: 'var(--text-muted)' }}>{t('login.subtitle')}</p>
        </div>
        {localOnly && (
          <p role="status" className="mb-4 rounded-lg bg-elevated p-3 text-sm text-secondary">
            {t('login.local_only')}
          </p>
        )}
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="relative">
            <input
              type={showPassword ? 'text' : 'password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={t('login.password_placeholder')}
              className="w-full rounded-lg px-3 py-2 pr-10 text-sm"
              style={{
                backgroundColor: 'var(--bg-primary)',
                border: `1px solid ${isError ? 'var(--color-error)' : 'var(--border)'}`,
                color: 'var(--text-primary)',
                outline: 'none',
              }}
              autoFocus
            />
            <button type="button" onClick={() => setShowPassword((v) => !v)}
              className="absolute right-2 top-1/2 -translate-y-1/2" style={{ color: 'var(--text-muted)' }}
              aria-label={showPassword ? t('login.hide_password') : t('login.show_password')}>
              {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
            </button>
          </div>
          <button type="submit" disabled={isPending || !password}
            className="w-full rounded-lg py-2 text-sm font-semibold transition-opacity disabled:opacity-50"
            style={{ backgroundColor: 'var(--accent)', color: '#fff' }}>
            {isPending ? t('login.logging_in') : t('login.log_in')}
          </button>
        </form>
      </div>
    </div>
  )
}
