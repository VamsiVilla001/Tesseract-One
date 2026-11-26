import { describe, expect, it, beforeEach } from 'vitest'
import { applyTheme, initialTheme, theme, toggleTheme } from './theme'

beforeEach(() => { localStorage.clear(); delete document.documentElement.dataset.theme })

describe('theme', () => {
  it('defaults to dark when nothing is saved and the OS has no light preference', () => {
    expect(initialTheme()).toBe('dark')
  })
  it('toggles, applies to the document and persists the choice', () => {
    applyTheme('dark', false)
    toggleTheme()
    expect(theme.value).toBe('light')
    expect(document.documentElement.dataset.theme).toBe('light')
    expect(initialTheme()).toBe('light')
    toggleTheme()
    expect(initialTheme()).toBe('dark')
  })
  it('ignores a corrupted saved value', () => {
    localStorage.setItem('tc-theme', 'neon')
    expect(initialTheme()).toBe('dark')
  })
})
