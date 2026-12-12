// Translations. The English text is the key: `t('Sign in')` returns the Dutch or
// German text when the dictionary has it and the English text otherwise, so a
// page that is not translated yet simply stays English.
import { ref } from 'vue'
import nl from './locales/nl'

const KEY = 'lang'

// `short` is what the picker shows; `name` is the language in its own words.
export const LANGS = [
  { code: 'en', short: 'ENG', name: 'English' },
  { code: 'nl', short: 'NL', name: 'Nederlands' },
]
const dictionaries = { nl }

export const lang = ref('en')

function pick(code) {
  return LANGS.some((l) => l.code === code) ? code : null
}

export function initLang() {
  let saved = null
  try { saved = localStorage.getItem(KEY) } catch { /* private mode */ }
  const fromBrowser = (typeof navigator !== 'undefined' ? navigator.languages || [navigator.language] : [])
    .map((l) => pick(String(l || '').slice(0, 2).toLowerCase())).find(Boolean)
  lang.value = pick(saved) || fromBrowser || 'en'
  document.documentElement.setAttribute('lang', lang.value)
}

export function setLang(code) {
  const next = pick(code) || 'en'
  lang.value = next
  try { localStorage.setItem(KEY, next) } catch { /* ignore */ }
  document.documentElement.setAttribute('lang', next)
}

const fill = (s, params) => (params ? s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m)) : s)

// Reads `lang`, so anything rendered with it updates when the language changes.
export function t(text, params) {
  const dict = dictionaries[lang.value]
  return fill((dict && dict[text]) || text, params)
}

// Singular or plural: tn('{n} server', '{n} servers', 3)
export function tn(one, many, n) {
  return t(n === 1 ? one : many, { n })
}

// Locale for dates and numbers.
export const localeTag = () => ({ en: 'en-GB', nl: 'nl-NL' }[lang.value] || 'en-GB')

export default {
  install(app) {
    app.config.globalProperties.$t = t
    app.config.globalProperties.$tn = tn
  },
}
