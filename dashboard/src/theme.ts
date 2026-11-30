// 'system' follows the OS; 'light' / 'dark' force it via <html data-theme>.
// index.html applies the saved choice before first paint, so there's no flash.

export const themes = ['system', 'light', 'dark'] as const
export type Theme = (typeof themes)[number]

const KEY = 'theme'

export function getTheme(): Theme {
  const saved = localStorage.getItem(KEY)
  return themes.includes(saved as Theme) ? (saved as Theme) : 'system'
}

export function setTheme(theme: Theme) {
  if (theme === 'system') {
    localStorage.removeItem(KEY)
    delete document.documentElement.dataset.theme
  } else {
    localStorage.setItem(KEY, theme)
    document.documentElement.dataset.theme = theme
  }
}
