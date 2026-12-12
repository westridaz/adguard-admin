import { createApp } from 'vue'
import { createPinia } from 'pinia'
import App from './App.vue'
import router from './router'
import { initTheme } from './theme'
import i18n, { initLang } from './i18n'
// Registers the save -> "pushing to servers" watcher.
import './syncActivity'
import './style.css'

initTheme()
initLang()
createApp(App).use(createPinia()).use(router).use(i18n).mount('#app')

// Register the PWA service worker (enables install + offline app shell).
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {})
  })
}
