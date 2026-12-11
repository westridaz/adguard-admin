<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from './stores/auth'
import { theme, toggleTheme } from './theme'
import { syncActivity, dismissSummary } from './syncActivity'
import Icon from './components/Icon.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuth()

const showShell = computed(() => route.name !== 'login' && auth.isAuthenticated)
const navOpen = ref(false)
// Close the mobile drawer on navigation.
watch(() => route.fullPath, () => { navOpen.value = false })

// One pinned link, then groups that fold away. Groups keep their open or
// closed state between visits, and the group holding the current page always
// opens when you arrive on it.
const home = { to: '/', label: 'Dashboard', icon: 'dashboard' }
const groups = computed(() => [
  { id: 'insight', label: 'Insight', items: [
    { to: '/traffic', label: 'Traffic', icon: 'traffic' },
    { to: '/query-log', label: 'Query Log', icon: 'log' },
  ] },
  { id: 'fleet', label: 'Fleet', items: [
    { to: '/zones', label: 'Zones', icon: 'zones' },
    { to: '/hosts', label: 'Hosts', icon: 'hosts' },
    { to: '/servers', label: 'Servers', icon: 'servers' },
    { to: '/load-balancers', label: 'Load Balancers', icon: 'balancers' },
  ] },
  { id: 'dns', label: 'DNS', items: [
    { to: '/records', label: 'DNS Records', icon: 'records' },
    { to: '/dns-settings', label: 'DNS Settings', icon: 'settings' },
    { to: '/filtering', label: 'Filtering', icon: 'filtering' },
  ] },
  { id: 'operations', label: 'Operations', items: [
    { to: '/updates', label: 'Updates', icon: 'updates' },
    ...(auth.isEditor ? [{ to: '/provision', label: 'Provisioning', icon: 'provision' }] : []),
  ] },
  ...(auth.isAdmin ? [{ id: 'admin', label: 'Administration', items: [
    { to: '/users', label: 'Users', icon: 'users' },
  ] }] : []),
])

const NAV_KEY = 'nav-groups'
const DEFAULT_OPEN = { insight: true, fleet: true, dns: true, operations: false, admin: false }
const openState = reactive({ ...DEFAULT_OPEN })
try { Object.assign(openState, JSON.parse(localStorage.getItem(NAV_KEY) || '{}')) } catch { /* private mode: defaults */ }
function saveOpen() { try { localStorage.setItem(NAV_KEY, JSON.stringify(openState)) } catch { /* ignore */ } }
const isActive = (item) => (item.to === '/' ? route.path === '/' : route.path === item.to || route.path.startsWith(item.to + '/'))
const hasActive = (g) => g.items.some(isActive)
const isOpen = (g) => !!openState[g.id]
function toggle(g) { openState[g.id] = !openState[g.id]; saveOpen() }
watch(() => route.path, () => {
  const g = groups.value.find(hasActive)
  if (g && !openState[g.id]) { openState[g.id] = true; saveOpen() }
}, { immediate: true })

// The "pushing changes" toast. Success fades on its own; a failure stays until
// dismissed, because it means a server did not get the change.
const syncToast = computed(() => {
  const s = syncActivity
  if (s.busy) {
    const n = (s.status?.running?.length || 0) + (s.status?.queued?.length || 0)
    return { kind: 'busy', text: n ? `Pushing changes to ${n} server${n === 1 ? '' : 's'}…` : 'Pushing changes…' }
  }
  const sum = s.summary
  if (!sum) return null
  if (sum.failed.length) {
    const first = sum.failed[0]
    const more = sum.failed.length > 1 ? ` (+${sum.failed.length - 1} more)` : ''
    return { kind: 'failed', text: `${sum.failed.length} of ${sum.count} server${sum.count === 1 ? '' : 's'} not fully updated — ${first.name}: ${first.error}${more}` }
  }
  return { kind: 'ok', text: `Changes pushed to ${sum.count} server${sum.count === 1 ? '' : 's'}` }
})
let fadeTimer = null
watch(() => syncActivity.summary, (sum) => {
  clearTimeout(fadeTimer)
  if (sum && !sum.failed.length) fadeTimer = setTimeout(dismissSummary, 4000)
})
function openFailed() {
  dismissSummary()
  router.push('/servers')
}

function logout() {
  auth.logout()
  router.push('/login')
}
</script>

<template>
  <div v-if="showShell" class="layout">
    <!-- Mobile top bar with hamburger -->
    <header class="mobile-topbar">
      <button class="hamburger" aria-label="Menu" :aria-expanded="navOpen" @click="navOpen = !navOpen"><Icon name="menu" :size="22" /></button>
      <img src="/icon.svg" class="brand-icon" alt="" />
      <span style="font-weight:700">AdGuard Admin</span>
    </header>
    <div v-if="navOpen" class="nav-overlay" @click="navOpen = false"></div>

    <aside class="sidebar" :class="{ open: navOpen }">
      <div class="brand">
        <img src="/icon.svg" class="brand-icon" alt="" />
        <span>AdGuard Admin</span>
      </div>
      <nav class="nav" aria-label="Main">
        <router-link :to="home.to" class="nav-home" :class="{ active: isActive(home) }">
          <Icon :name="home.icon" />{{ home.label }}
        </router-link>
        <div v-for="g in groups" :key="g.id" class="nav-group" :class="{ open: isOpen(g) }">
          <button class="nav-group-head" type="button" :aria-expanded="isOpen(g)" :aria-controls="'nav-' + g.id" @click="toggle(g)">
            <span>{{ g.label }}</span>
            <span v-if="!isOpen(g) && hasActive(g)" class="nav-dot" title="Current page is in this group"></span>
            <Icon name="chevron" :size="14" class="chev" />
          </button>
          <div :id="'nav-' + g.id" class="nav-group-body" :inert="isOpen(g) ? null : ''">
            <div class="nav-group-inner">
              <router-link v-for="item in g.items" :key="item.to" :to="item.to" :class="{ active: isActive(item) }">
                <Icon :name="item.icon" />{{ item.label }}
              </router-link>
            </div>
          </div>
        </div>
      </nav>
      <div class="sidebar-footer">
        <div class="flex gap-between">
          <div>
            <div class="user">{{ auth.user?.username }}</div>
            <div class="role">{{ auth.user?.role }}</div>
          </div>
          <div class="flex" style="gap:6px">
            <button class="btn btn-sm btn-icon" :title="theme === 'dark' ? 'Light mode' : 'Dark mode'" @click="toggleTheme">
              <Icon :name="theme === 'dark' ? 'sun' : 'moon'" :size="16" />
            </button>
            <button class="btn btn-sm" @click="logout">Sign out</button>
          </div>
        </div>
      </div>
    </aside>
    <div class="main">
      <router-view />
    </div>
    <div v-if="syncToast" class="sync-toast" :class="syncToast.kind" role="status" aria-live="polite">
      <span v-if="syncToast.kind === 'busy'" class="spinner dark"></span>
      <span v-else-if="syncToast.kind === 'ok'" aria-hidden="true">✓</span>
      <span v-else>⚠</span>
      <span class="sync-toast-text" :title="syncToast.text">{{ syncToast.text }}</span>
      <button v-if="syncToast.kind === 'failed'" class="btn btn-sm" @click="openFailed">Servers</button>
      <button v-if="syncToast.kind !== 'busy'" class="btn btn-sm btn-icon" aria-label="Dismiss" @click="dismissSummary">×</button>
    </div>
  </div>
  <router-view v-else />
</template>
