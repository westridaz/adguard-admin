<script setup>
// Sources: where the domains come from. Built-in sources are scraped from
// fraud-warning sites; imported ones are lists downloaded from a URL.
import { ref, computed, onMounted, onUnmounted } from 'vue'
import api from '../api'
import { useAuth } from '../stores/auth'
import Modal from '../components/Modal.vue'

const auth = useAuth()
const sources = ref([])
const error = ref('')
const msg = ref('')
const loading = ref(true)
const busy = ref(0)

const num = (n) => (n == null ? '—' : Number(n).toLocaleString())
function fmt(d) { return d ? new Date(d).toLocaleString() : '—' }
function ago(d) {
  if (!d) return 'never'
  const s = Math.max(0, (Date.now() - new Date(d.endsWith('Z') || d.includes('+') ? d : d + 'Z').getTime()) / 1000)
  return s < 90 ? 'just now' : s < 5400 ? `${Math.round(s / 60)} min ago` : s < 129600 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`
}
const state = (s) => (!s.enabled ? 'off' : s.last_error ? 'error' : s.last_ok_at ? 'ok' : 'new')

async function load() {
  try { sources.value = (await api.get('/lists/sources')).data; error.value = '' }
  catch (e) { error.value = e.response?.data?.detail || 'Could not load sources' } finally { loading.value = false }
}
let timer = null
onMounted(() => { load(); timer = setInterval(() => { if (!document.hidden && !busy.value) load() }, 15000) })
onUnmounted(() => clearInterval(timer))

async function toggle(s) {
  try { await api.patch(`/lists/sources/${s.id}`, { enabled: !s.enabled }); await load() }
  catch (e) { error.value = e.response?.data?.detail || 'Could not change the source' }
}
async function refreshNow(s) {
  busy.value++; msg.value = ''; error.value = ''
  try {
    const r = (await api.post(`/lists/sources/${s.id}/refresh`)).data
    if (r.ok) msg.value = `${s.name}: ${r.message}`; else error.value = `${s.name}: ${r.message}`
    await load()
  } catch (e) { error.value = e.response?.data?.detail || 'Refresh failed' } finally { busy.value-- }
}

// ---- add / edit ----
const FORMATS = [
  ['auto', 'Detect automatically (blocking)'], ['domains', 'Plain domains, one per line'], ['adguard', 'AdGuard syntax (||example.com^)'],
  ['hosts', 'Hosts file (0.0.0.0 example.com)'], ['allow-adguard', 'Allow: AdGuard syntax (@@||example.com^)'], ['allow-domains', 'Allow: plain domains'],
]
const INTERVALS = [[1, 'Every hour'], [6, 'Every 6 hours'], [12, 'Every 12 hours'], [24, 'Daily'], [72, 'Every 3 days'], [168, 'Weekly']]
const scrapers = ref([])
const show = ref(false)
const editing = ref(null)
const addType = ref('url')
const form = ref({})
const formError = ref('')
const saving = ref(false)
const builtin = computed(() => editing.value?.kind === 'builtin')

async function open(s) {
  editing.value = s
  formError.value = ''
  addType.value = 'url'
  form.value = s ? { name: s.name, url: s.url, format: s.format, interval_hours: s.interval_hours }
    : { name: '', url: '', format: 'auto', interval_hours: 24, scraper: '' }
  show.value = true
  if (!s) {
    try { scrapers.value = (await api.get('/lists/scrapers')).data } catch { scrapers.value = [] }
    form.value.scraper = scrapers.value.find((x) => !x.added)?.key || ''
  }
}
async function save() {
  formError.value = ''; saving.value = true
  try {
    if (editing.value) {
      const patch = builtin.value ? { interval_hours: form.value.interval_hours } : { ...form.value }
      await api.patch(`/lists/sources/${editing.value.id}`, patch)
    } else {
      if (addType.value === 'scraper') {
        if (!form.value.scraper) { formError.value = 'There is no site left to add.'; saving.value = false; return }
        await api.post('/lists/sources', { scraper: form.value.scraper, interval_hours: form.value.interval_hours, enabled: true })
      } else {
        await api.post('/lists/sources', { name: form.value.name, url: form.value.url, format: form.value.format,
          interval_hours: form.value.interval_hours, enabled: true })
      }
    }
    show.value = false; await load()
  } catch (e) { formError.value = e.response?.data?.detail || 'Save failed' } finally { saving.value = false }
}
async function remove(s) {
  if (!confirm(`Delete "${s.name}"? It is taken out of every list that uses it.`)) return
  try { await api.delete(`/lists/sources/${s.id}`); show.value = false; await load() }
  catch (e) { error.value = e.response?.data?.detail || 'Delete failed' }
}

// ---- history ----
const history = ref(null)
const events = ref([])
async function openHistory(s) {
  history.value = s; events.value = []
  try { events.value = (await api.get(`/lists/sources/${s.id}/events`)).data } catch { /* shown empty */ }
}
</script>

<template>
  <div class="topbar">
    <h1>Sources</h1>
    <button v-if="auth.isEditor" class="btn btn-primary" @click="open(null)">+ Add source</button>
  </div>
  <div class="content">
    <div v-if="msg" class="alert alert-success" @click="msg = ''">{{ msg }}</div>
    <div v-if="error" class="alert alert-error" @click="error = ''">{{ error }}</div>
    <p class="muted" style="margin-top:0">
      Sources are where domains come from: a list you import from a web address, or a site this app reads for
      you. They refresh on a schedule, and if a refresh fails the last good domains stay in use.
      Build lists from them on the Blocklists and Allowlists tabs.
    </p>

    <div class="card">
      <table class="stack">
        <thead><tr><th>Source</th><th>Type</th><th>Domains</th><th>Last refresh</th><th>Status</th><th></th></tr></thead>
        <tbody>
          <tr v-for="s in sources" :key="s.id">
            <td class="c-host" data-label="Source">
              <strong>{{ s.name }}</strong>
              <div class="muted mono" style="max-width:340px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" :title="s.url">{{ s.url }}</div>
            </td>
            <td data-label="Type">
              <span class="badge" :class="s.role === 'allowlist' ? 'synced' : 'drift'">{{ s.role === 'allowlist' ? 'allow' : 'block' }}</span>
              <span class="muted" style="margin-left:6px">{{ s.kind === 'builtin' ? 'scraped site' : 'imported list' }}</span>
            </td>
            <td data-label="Domains">{{ num(s.domain_count) }}</td>
            <td data-label="Last refresh"><span :title="fmt(s.last_ok_at)">{{ ago(s.last_ok_at) }}</span></td>
            <td data-label="Status">
              <span v-if="state(s) === 'off'" class="badge offline">off</span>
              <span v-else-if="state(s) === 'ok'" class="badge synced">ok</span>
              <span v-else-if="state(s) === 'new'" class="badge">waiting</span>
              <div v-else class="hint" style="color:var(--red);max-width:300px" :title="s.last_error">{{ s.last_error }}</div>
              <div v-if="state(s) === 'error' && s.last_ok_at" class="hint">still using the list from {{ ago(s.last_ok_at) }}</div>
            </td>
            <td class="row-actions">
              <button v-if="auth.isEditor" class="btn btn-sm" :disabled="busy > 0 || !s.enabled" @click="refreshNow(s)">Refresh</button>
              <button class="btn btn-sm" @click="openHistory(s)">History</button>
              <button v-if="auth.isEditor" class="btn btn-sm" @click="open(s)">Edit</button>
              <button v-if="auth.isEditor" class="badge" :class="s.enabled ? 'synced' : 'offline'" style="cursor:pointer;border:none"
                      @click="toggle(s)">{{ s.enabled ? 'on' : 'off' }}</button>
            </td>
          </tr>
          <tr v-if="!sources.length && !loading"><td colspan="6" class="empty">No sources yet. Add a list from a web address, or a site this app can read.</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <Modal v-if="show" :title="editing ? editing.name : 'Add source'" @close="show = false">
    <div v-if="formError" class="alert alert-error">{{ formError }}</div>
    <div v-if="!editing" class="form-row">
      <label>Type</label>
      <div class="segmented" role="radiogroup" aria-label="Type">
        <button type="button" role="radio" :aria-checked="addType === 'url'" :class="{ on: addType === 'url' }" @click="addType = 'url'">List from a web address</button>
        <button type="button" role="radio" :aria-checked="addType === 'scraper'" :class="{ on: addType === 'scraper' }" @click="addType = 'scraper'">Scraped site</button>
      </div>
    </div>
    <div v-if="!editing && addType === 'scraper'" class="form-row">
      <label>Site</label>
      <select v-model="form.scraper">
        <option v-for="x in scrapers" :key="x.key" :value="x.key" :disabled="x.added">{{ x.name }}{{ x.added ? ' (added)' : '' }}</option>
      </select>
      <div class="hint">This app reads the warnings published on the site and keeps the domains it finds. If the site changes its layout, the refresh fails and the last good domains stay in use.</div>
    </div>
    <template v-if="!builtin && (editing || addType === 'url')">
      <div class="form-row"><label>Name</label><input v-model="form.name" placeholder="Hagezi Pro" /></div>
      <div class="form-row"><label>URL</label><input v-model="form.url" placeholder="https://example.com/list.txt" />
        <div class="hint">Must be https and a public address.</div></div>
      <div class="form-row"><label>Format</label>
        <select v-model="form.format"><option v-for="f in FORMATS" :key="f[0]" :value="f[0]">{{ f[1] }}</option></select>
        <div class="hint">Allow formats make this an allow source; it can then only go into allowlists.</div></div>
    </template>
    <p v-else-if="builtin" class="muted" style="margin-top:0">This site is read from <span class="mono">{{ editing.url }}</span>.</p>
    <div class="form-row"><label>Refresh</label>
      <select v-model="form.interval_hours"><option v-for="i in INTERVALS" :key="i[0]" :value="i[0]">{{ i[1] }}</option></select></div>
    <template #footer>
      <button v-if="editing" class="btn btn-danger" style="margin-right:auto" @click="remove(editing)">Delete</button>
      <button class="btn" @click="show = false">Cancel</button>
      <button class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? 'Saving…' : 'Save' }}</button>
    </template>
  </Modal>

  <Modal v-if="history" size="lg" :title="`${history.name}: history`" @close="history = null">
    <table v-if="events.length">
      <thead><tr><th>When</th><th>Result</th><th>Added</th><th>Removed</th></tr></thead>
      <tbody>
        <tr v-for="e in events" :key="e.id">
          <td>{{ fmt(e.at + (e.at.endsWith('Z') || e.at.includes('+') ? '' : 'Z')) }}</td>
          <td><span :class="e.ok ? '' : 'text-red'" :style="e.ok ? '' : 'color:var(--red)'">{{ e.message }}</span></td>
          <td>{{ e.added == null ? '—' : '+' + num(e.added) }}</td><td>{{ e.removed == null ? '—' : '−' + num(e.removed) }}</td>
        </tr>
      </tbody>
    </table>
    <p v-else class="muted">No refreshes yet.</p>
  </Modal>
</template>
