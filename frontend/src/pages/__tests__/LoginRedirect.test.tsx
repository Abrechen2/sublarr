/**
 * Signing in must ask for the password once. The guard reads the cached
 * auth status, so the page may only move on after that status was refetched.
 */
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { AuthGuard } from '@/components/auth/AuthGuard'
import { LoginPage } from '../Login'
import { SetupPage } from '../Setup'

const server = { configured: true, enabled: true, authenticated: false }

vi.mock('@/api/client', () => ({
  getAuthStatus: vi.fn(async () => {
    await new Promise((r) => setTimeout(r, 20))
    return { ...server }
  }),
  login: vi.fn(async () => {
    server.authenticated = true
  }),
  setupAuth: vi.fn(async () => {
    server.configured = true
    server.authenticated = true
  }),
}))
vi.mock('@/contexts/socketReconnect', () => ({ notifyAuthChanged: vi.fn() }))
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }))

function renderApp(start: string) {
  const client = new QueryClient()
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[start]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/setup" element={<SetupPage />} />
          <Route path="/*" element={<AuthGuard><p>app</p></AuthGuard>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const passwordFields = () => document.querySelectorAll('input[type="password"]')

describe('sign-in', () => {
  it('opens the app after one password entry', async () => {
    Object.assign(server, { configured: true, authenticated: false })
    renderApp('/')
    await waitFor(() => expect(passwordFields()).toHaveLength(1))

    fireEvent.change(passwordFields()[0], { target: { value: 'secret-pass' } })
    fireEvent.submit(passwordFields()[0].closest('form')!)

    expect(await screen.findByText('app')).toBeInTheDocument()
  })

  it('opens the app after the password is set up', async () => {
    Object.assign(server, { configured: false, authenticated: false })
    // As in the app: the guard sends a fresh install to /setup and keeps that status cached.
    renderApp('/')
    await waitFor(() => expect(passwordFields().length).toBeGreaterThan(0))

    for (const field of passwordFields()) {
      fireEvent.change(field, { target: { value: 'secret-pass-123' } })
    }
    fireEvent.submit(passwordFields()[0].closest('form')!)

    expect(await screen.findByText('app')).toBeInTheDocument()
  })
})
