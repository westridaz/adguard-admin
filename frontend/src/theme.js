import { ref } from 'vue'

const KEY = 'theme'
// `theme` is what is on screen (light or dark); `themePref` is the choice,
// which can also be "system" to follow the operating system.
export const theme = ref('light')
export const themePref = ref('system')

const mq = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null

function apply() {
  const t = themePref.value === 'system' ? (mq && mq.matches ? 'dark' : 'light') : themePref.value
  document.documentElement.setAttribute('data-theme', t)
  theme.value = t
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', t === 'dark' ? '#0a0f18' : '#2c8149')
}

export function initTheme() {
  let saved = null
  try { saved = localStorage.getItem(KEY) } catch { /* private mode */ }
  themePref.value = ['system', 'light', 'dark'].includes(saved) ? saved : 'system'
  apply()
  if (mq && mq.addEventListener) mq.addEventListener('change', () => { if (themePref.value === 'system') apply() })
}

export function setThemePref(p) {
  themePref.value = p
  try { localStorage.setItem(KEY, p) } catch { /* ignore */ }
  apply()
}

export function toggleTheme() {
  setThemePref(theme.value === 'dark' ? 'light' : 'dark')
}
