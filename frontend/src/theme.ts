import { ref } from 'vue'

export type Theme = 'dark' | 'light'
const KEY = 'tc-theme'

/** Saved choice wins; otherwise follow the operating system; dark is the design system's native theme. */
export function initialTheme(): Theme {
  const saved = (() => { try { return localStorage.getItem(KEY) } catch { return null } })()
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}

export const theme = ref<Theme>('dark')

export function applyTheme(t: Theme, persist = true) {
  theme.value = t
  document.documentElement.dataset.theme = t
  if (persist) { try { localStorage.setItem(KEY, t) } catch { /* private mode: keep in memory only */ } }
}

export const toggleTheme = () => applyTheme(theme.value === 'dark' ? 'light' : 'dark')
