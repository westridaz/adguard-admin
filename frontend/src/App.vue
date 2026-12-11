<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from './stores/auth'
import { fleet, startFleetPolling, stopFleetPolling } from './fleetStatus'
import { syncActivity, dismissSummary } from './syncActivity'
import Icon from './components/Icon.vue'
import ThemeSwitch from './components/ThemeSwitch.vue'
import CommandPalette from './components/CommandPalette.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuth()

const showShell = computed(() => route.name !== 'login' && auth.isAuthenticated)
const navOpen = ref(false)
// Close the mobile drawer on navigation.
watch(() => route.fullPath, () => { navOpen.value = false })

// Six sections in the menu. Each section's pages show as tabs above the page,
// so the sidebar stays short however many pages the app has.
const sections = computed(() => [
  { id: 'overview', label: 'Overview', icon: 'dashboard', items: [
    { to: '/', label: 'Overview' },
  ] },
  { id: 'insights', label: 'Insights', icon: 'traffic', items: [
    { to: '/traffic', label: 'Traffic' },
    { to: '/query-log', label: 'Query Log' },
  ] },
  { id: 'fleet', label: 'Fleet', icon: 'zones', items: [
    { to: '/zones', label: 'Zones' },
    { to: '/hosts', label: 'Hosts' },
    { to: '/servers', label: 'Servers' },
    { to: '/load-balancers', label: 'Load Balancers' },
  ] },
  { id: 'dns', label: 'DNS', icon: 'servers', items: [
    { to: '/records', label: 'Records' },
    { to: '/dns-settings', label: 'Upstreams' },
    { to: '/filtering', label: 'Filtering' },
    { to: '/settings', label: 'Settings' },
    { to: '/clients', label: 'Clients' },
  ] },
  { id: 'lists', label: 'Lists', icon: 'lists', items: [
    { to: '/lists/blocklists', label: 'Blocklists' },
    { to: '/lists/allowlists', label: 'Allowlists' },
    { to: '/lists/sources', label: 'Sources' },
  ] },
  { id: 'system', label: 'System', icon: 'settings', items: [
    { to: '/updates', label: 'Updates' },
    ...(auth.isEditor ? [{ to: '/provision', label: 'Provisioning' }] : []),
    ...(auth.isAdmin ? [{ to: '/users', label: 'Users' }] : []),
  ] },
])
const isActive = (item) => (item.to === '/' ? route.path === '/' : route.path === item.to || route.path.startsWith(item.to + '/'))
const current = computed(() => sections.value.find((sec) => sec.items.some(isActive)) || null)
const currentItem = computed(() => current.value?.items.find(isActive) || null)
const paletteItems = computed(() => sections.value.flatMap((sec) => sec.items.map((i) => ({ ...i, section: sec.label }))))

// Sidebar can fold to an icon rail on wide screens.
let savedCollapsed = false
try { savedCollapsed = localStorage.getItem('nav-collapsed') === '1' } catch { /* ignore */ }
const collapsed = ref(savedCollapsed)
function toggleCollapsed() {
  collapsed.value = !collapsed.value
  try { localStorage.setItem('nav-collapsed', collapsed.value ? '1' : '0') } catch { /* ignore */ }
}

// Status pill and bell come from the same attention list as the Overview page.
const critical = computed(() => fleet.attention.filter((i) => i.severity === 'critical').length)
const warnings = computed(() => fleet.attention.filter((i) => i.severity === 'warning').length)
const status = computed(() => {
  if (critical.value) return { kind: 'critical', text: `${critical.value} critical issue${critical.value === 1 ? '' : 's'}` }
  if (warnings.value) return { kind: 'warning', text: `${warnings.value} warning${warnings.value === 1 ? '' : 's'}` }
  return { kind: 'ok', text: 'Operational' }
})

const paletteOpen = ref(false)
const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '')
function onGlobalKey(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k' && showShell.value) {
    e.preventDefault()
    paletteOpen.value = !paletteOpen.value
  }
}

const userMenu = ref(false)
const userBox = ref(null)
function onDocClick(e) {
  if (userMenu.value && userBox.value && !userBox.value.contains(e.target)) userMenu.value = false
}
function onUserKey(e) { if (e.key === 'Escape') userMenu.value = false }
onMounted(() => {
  document.addEventListener('keydown', onGlobalKey)
  document.addEventListener('click', onDocClick)
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onGlobalKey)
  document.removeEventListener('click', onDocClick)
  stopFleetPolling()
})
watch(showShell, (on) => { if (on) startFleetPolling(); else stopFleetPolling() }, { immediate: true })
watch(() => route.path, () => { userMenu.value = false })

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
  <div v-if="showShell" class="layout" :class="{ collapsed }">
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
        <div class="brand-text">
          <span class="brand-name">AdGuard Admin</span>
          <span class="brand-sub">DNS fleet manager</span>
        </div>
        <button class="icon-btn collapse-btn" type="button" :aria-label="collapsed ? 'Expand menu' : 'Collapse menu'"
                :title="collapsed ? 'Expand menu' : 'Collapse menu'" @click="toggleCollapsed">
          <Icon name="panel" :size="18" />
        </button>
      </div>
      <nav class="nav" aria-label="Main">
        <router-link v-for="sec in sections" :key="sec.id" :to="sec.items[0].to" class="nav-item"
                     :class="{ active: current?.id === sec.id }" :title="sec.label"
                     :aria-current="current?.id === sec.id ? 'page' : null">
          <Icon :name="sec.icon" :size="20" /><span class="nav-label">{{ sec.label }}</span>
        </router-link>
      </nav>
      <div class="sidebar-footer" ref="userBox" @keydown="onUserKey">
        <div v-if="userMenu" class="user-menu" role="menu">
          <div class="user-menu-row"><span>Theme</span><ThemeSwitch /></div>
          <button class="menu-item" type="button" role="menuitem" @click="logout"><Icon name="logout" :size="16" /> Sign out</button>
        </div>
        <button class="user-card" type="button" :aria-expanded="userMenu" aria-haspopup="menu" @click="userMenu = !userMenu">
          <span class="avatar">{{ (auth.user?.username || '?').slice(0, 1).toUpperCase() }}</span>
          <span class="user-text">
            <span class="user">{{ auth.user?.username }}</span>
            <span class="role">{{ auth.user?.role }}</span>
          </span>
          <Icon name="chevron" :size="14" class="chev" />
        </button>
      </div>
    </aside>
    <div class="main" :class="{ collapsed }">
      <header class="shell-top">
        <nav class="crumbs" aria-label="Breadcrumb">
          <span class="crumb-root">AdGuard Admin</span>
          <template v-if="current">
            <Icon name="chevron" :size="14" class="crumb-sep" />
            <span :class="{ 'crumb-current': current.items.length === 1 }">{{ current.label }}</span>
            <template v-if="current.items.length > 1 && currentItem">
              <Icon name="chevron" :size="14" class="crumb-sep" />
              <span class="crumb-current">{{ currentItem.label }}</span>
            </template>
          </template>
        </nav>
        <div class="shell-tools">
          <router-link to="/" class="status-pill" :class="status.kind" :title="'Open the Overview'">
            <span class="status-dot" aria-hidden="true"></span>{{ status.text }}
          </router-link>
          <button class="search-btn" type="button" @click="paletteOpen = true" aria-label="Search pages">
            <Icon name="search" :size="16" /><span>Search</span><kbd>{{ isMac ? '⌘K' : 'Ctrl+K' }}</kbd>
          </button>
          <ThemeSwitch />
          <router-link to="/" class="bell" :aria-label="fleet.attention.length ? fleet.attention.length + ' items need attention' : 'No alerts'" title="Needs attention">
            <Icon name="bell" :size="18" />
            <span v-if="fleet.attention.length" class="bell-count" :class="{ crit: critical }">{{ fleet.attention.length }}</span>
          </router-link>
        </div>
      </header>
      <nav v-if="current && current.items.length > 1" class="tabs" aria-label="Section pages">
        <router-link v-for="item in current.items" :key="item.to" :to="item.to" class="tab" :class="{ active: isActive(item) }">{{ item.label }}</router-link>
      </nav>
      <router-view />
    </div>
    <CommandPalette :open="paletteOpen" :items="paletteItems" @close="paletteOpen = false" />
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
