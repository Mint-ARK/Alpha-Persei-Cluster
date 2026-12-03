import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react'

export type ThemeMode = 'light' | 'dark' | 'system'

export const THEME_STORAGE_KEY = 'gm_theme_mode'

type ThemeContextValue = {
  mode: ThemeMode
  setMode: (mode: ThemeMode) => void
  resolved: 'light' | 'dark'
  systemResolved: 'light' | 'dark'
}

const ThemeContext = createContext<ThemeContextValue>({
  mode: 'system',
  setMode: () => {},
  resolved: 'light',
  systemResolved: 'light',
})

const QUERY = '(prefers-color-scheme: dark)'

function isValidThemeMode(value: unknown): value is ThemeMode {
  return value === 'light' || value === 'dark' || value === 'system'
}

/**
 * HeroUI v3 的深色主题由根节点的 data-theme 驱动（也支持 .dark 类）。
 * 这里同时维护 light / dark / system 三态并持久化至 localStorage，system 自动跟随系统偏好。
 */
export function ThemeProvider({ children }: { children: ReactNode }) {
  const [mode, setModeState] = useState<ThemeMode>(() => {
    if (typeof window === 'undefined') return 'system'
    const searchVal = new URLSearchParams(window.location.search).get('theme')
    const hashVal = window.location.hash.includes('theme=dark') ? 'dark' : null
    const overrideVal = searchVal || hashVal
    if (isValidThemeMode(overrideVal)) return overrideVal
    try {
      const saved = window.localStorage.getItem(THEME_STORAGE_KEY)
      if (isValidThemeMode(saved)) return saved
    } catch {
      // ignore storage failure
    }
    return 'system'
  })

  const [systemDark, setSystemDark] = useState(
    () => typeof window !== 'undefined' && window.matchMedia(QUERY).matches,
  )

  useEffect(() => {
    const media = window.matchMedia(QUERY)
    const onChange = (event: MediaQueryListEvent) => setSystemDark(event.matches)
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  const setMode = useCallback((next: ThemeMode) => {
    setModeState(next)
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, next)
    } catch {
      // ignore storage failure
    }
  }, [])

  const systemResolved: 'light' | 'dark' = systemDark ? 'dark' : 'light'
  const resolved: 'light' | 'dark' = mode === 'system' ? systemResolved : mode

  useEffect(() => {
    document.documentElement.dataset.theme = resolved
  }, [resolved])

  const value = useMemo(
    () => ({ mode, setMode, resolved, systemResolved }),
    [mode, setMode, resolved, systemResolved],
  )

  return <ThemeContext value={value}>{children}</ThemeContext>
}

export function useTheme() {
  return useContext(ThemeContext)
}
