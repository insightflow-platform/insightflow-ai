import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, clearSession, getStoredUser, getToken, setSession, setUnauthorizedHandler } from './api'
import { ar, en, type Key, type Lang } from './i18n'
import type { LoginResponse, User } from './types'

const LANG_KEY = 'insightflow.lang'
const dicts = { en, ar } as const

interface I18nCtx {
  lang: Lang
  setLang: (l: Lang) => void
  t: (key: Key, vars?: Record<string, string | number>) => string
  /** Translate a dynamic API value (e.g. kpi.revenue) and fall back to the API-provided text. */
  td: (prefix: string, value: string, fallback?: string) => string
}
const I18n = createContext<I18nCtx>(null as unknown as I18nCtx)
export const useI18n = () => useContext(I18n)

export function I18nProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => (localStorage.getItem(LANG_KEY) === 'ar' ? 'ar' : 'en'))
  useEffect(() => {
    document.documentElement.lang = lang
    document.documentElement.dir = lang === 'ar' ? 'rtl' : 'ltr'
    localStorage.setItem(LANG_KEY, lang)
  }, [lang])
  const value = useMemo<I18nCtx>(() => {
    const d = dicts[lang] as Record<string, string>
    const interpolate = (s: string, vars?: Record<string, string | number>) =>
      vars ? s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? '')) : s
    return {
      lang,
      setLang: setLangState,
      t: (key, vars) => interpolate(d[key] ?? (en as Record<string, string>)[key] ?? key, vars),
      td: (prefix, value, fallback) => d[`${prefix}.${value}`] ?? fallback ?? value,
    }
  }, [lang])
  return <I18n.Provider value={value}>{children}</I18n.Provider>
}

export type Role = 'viewer' | 'analyst' | 'manager' | 'admin'
const RANK: Record<string, number> = { viewer: 0, analyst: 1, manager: 2, admin: 3 }
export const roleAtLeast = (role: string | undefined, min: Role) => (RANK[role ?? ''] ?? -1) >= RANK[min]

interface AuthCtx {
  user: User | null
  isAdmin: boolean
  /** True when the signed-in role is at least `min` (viewer < analyst < manager < admin). */
  can: (min: Role) => boolean
  login: (username: string, password: string) => Promise<void>
  guest: () => Promise<void>
  logout: () => void
}
const Auth = createContext<AuthCtx>(null as unknown as AuthCtx)
export const useAuth = () => useContext(Auth)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => (getToken() ? getStoredUser<User>() : null))
  const logout = useCallback(() => {
    clearSession()
    setUser(null)
  }, [])
  useEffect(() => setUnauthorizedHandler(() => setUser(null)), [])
  // Refresh the role from the server so nav gating follows the real token, not stale local storage.
  const signedIn = !!user
  useEffect(() => {
    if (!signedIn) return
    const ctl = new AbortController()
    api.get<{ username: string; role: string }>('/auth/me', undefined, ctl.signal)
      .then((me) => setUser((u) => {
        if (!u || u.role === me.role) return u
        const next = { ...u, role: me.role }
        setSession(getToken() ?? '', next)
        return next
      }))
      .catch(() => { /* 401 is handled by the api layer; other failures keep the stored role */ })
    return () => ctl.abort()
  }, [signedIn])
  const login = useCallback(async (username: string, password: string) => {
    const res = await api.login<LoginResponse>({ username, password })
    setSession(res.access_token, res.user)
    setUser(res.user)
  }, [])
  const guest = useCallback(async () => {
    const res = await api.guest<LoginResponse>()
    setSession(res.access_token, res.user)
    setUser(res.user)
  }, [])
  const value = useMemo(() => ({ user, isAdmin: user?.role === 'admin', can: (min: Role) => roleAtLeast(user?.role, min), login, guest, logout }), [user, login, guest, logout])
  return <Auth.Provider value={value}>{children}</Auth.Provider>
}

// ---------------------------------------------------------------- theme (light / dark / system)
export type ThemePref = 'light' | 'dark' | 'system'
const THEME_KEY = 'insightflow.theme'
interface ThemeCtx { pref: ThemePref; theme: 'light' | 'dark'; setPref: (p: ThemePref) => void; toggle: () => void }
const Theme = createContext<ThemeCtx>(null as unknown as ThemeCtx)
export const useTheme = () => useContext(Theme)

const systemDark = () => typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [pref, setPrefState] = useState<ThemePref>(() => (localStorage.getItem(THEME_KEY) as ThemePref) || 'system')
  const [sys, setSys] = useState(systemDark)
  useEffect(() => {
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const f = () => setSys(mq.matches)
    mq.addEventListener('change', f)
    return () => mq.removeEventListener('change', f)
  }, [])
  const theme: 'light' | 'dark' = pref === 'system' ? (sys ? 'dark' : 'light') : pref
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem(THEME_KEY, pref)
  }, [theme, pref])
  const value = useMemo<ThemeCtx>(() => ({
    pref, theme, setPref: setPrefState,
    toggle: () => setPrefState(theme === 'dark' ? 'light' : 'dark'),
  }), [pref, theme])
  return <Theme.Provider value={value}>{children}</Theme.Provider>
}
