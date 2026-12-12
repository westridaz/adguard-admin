<script setup>
import ListsNav from '../components/ListsNav.vue'
import TableSearch from '../components/TableSearch.vue'
import TablePager from '../components/TablePager.vue'
import { usePaged } from '../utils/paged'
// Sources: where the domains come from. Built-in sources are scraped from
// fraud-warning sites; imported ones are lists downloaded from a URL.
import { ref, computed, onMounted, onUnmounted } from 'vue'
import api from '../api'
import { useAuth } from '../stores/auth'
import Modal from '../components/Modal.vue'
import Icon from '../components/Icon.vue'
import ActionMenu from '../components/ActionMenu.vue'

const auth = useAuth()
const sources = ref([])
const paged = usePaged(sources, (s) => `${s.name} ${s.url}`)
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
// When the background job will fetch this source next.
function nextRefresh(s) {
  if (!s.enabled) return '—'
  if (!s.last_attempt_at) return 'Soon'
  const at = s.last_attempt_at
  const last = new Date(at.endsWith('Z') || at.includes('+') ? at : at + 'Z').getTime()
  const wait = (s.last_error ? 5 / 60 : Math.max(1, s.interval_hours)) * 3600 * 1000
  const left = Math.round((last + wait - Date.now()) / 60000)
  if (left <= 0) return 'Due now'
  const h = Math.floor(left / 60), m = left % 60
  return h ? `${h} h ${m} min` : `${m} min`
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
const FORMATS = {
  blocklist: [['auto', 'Detect automatically'], ['domains', 'Plain domains, one per line'], ['adguard', 'AdGuard syntax (||example.com^)'],
    ['hosts', 'Hosts file (0.0.0.0 example.com)']],
  allowlist: [['allow-auto', 'Detect automatically'], ['allow-domains', 'Plain domains, one per line'],
    ['allow-adguard', 'AdGuard syntax (@@||example.com^)']],
}
const formatOptions = computed(() => FORMATS[form.value.type] || FORMATS.blocklist)
function onTypeChange() {
  if (!formatOptions.value.some((f) => f[0] === form.value.format)) form.value.format = formatOptions.value[0][0]
}
const INTERVALS = [[1, 'Every hour'], [6, 'Every 6 hours'], [12, 'Every 12 hours'], [24, 'Daily'], [72, 'Every 3 days'], [168, 'Weekly']]
const show = ref(false)
const editing = ref(null)
const form = ref({})
const formError = ref('')
const saving = ref(false)

function open(s) {
  editing.value = s
  formError.value = ''
  form.value = s ? { name: s.name, url: s.url, type: s.role, format: s.format, interval_hours: s.interval_hours }
    : { name: '', url: '', type: 'blocklist', format: 'auto', interval_hours: 24 }
  show.value = true
}
function bodyOf() {
  const { type, ...rest } = form.value
  return rest
}
async function save() {
  formError.value = ''; saving.value = true
  try {
    if (editing.value) {
      await api.patch(`/lists/sources/${editing.value.id}`, bodyOf())
    } else {
      await api.post('/lists/sources', { ...bodyOf(), enabled: true })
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
  <ListsNav />
  <div class="topbar">
    <h1>Sources</h1>
    <button v-if="auth.isEditor" class="btn btn-primary" @click="open(null)">+ Add source</button>
  </div>
  <div class="content">
    <div v-if="msg" class="alert alert-success" @click="msg = ''">{{ msg }}</div>
    <div v-if="error" class="alert alert-error" @click="error = ''">{{ error }}</div>
    <p class="muted" style="margin-top:0">
      Sources are lists you import from a web address. They refresh on a schedule, and if a refresh fails the
      last good domains stay in use.
      Build lists from them on the Blocklists and Allowlists tabs.
    </p>

    <TableSearch v-model="paged.query.value" :total="sources.length" placeholder="Search sources" />
    <div class="card">
      <table class="stack">
        <thead><tr><th>Source</th><th>Type</th><th>Status</th><th>Domains</th><th>Last refresh</th><th>Next refresh</th><th></th></tr></thead>
        <tbody>
          <tr v-for="s in paged.shown.value" :key="s.id">
            <td class="c-host" data-label="Source"><strong>{{ s.name }}</strong></td>
            <td data-label="Type">
              <span class="badge" :class="s.role === 'allowlist' ? 'synced' : 'drift'">{{ s.role === 'allowlist' ? 'Allowlist' : 'Blocklist' }}</span>
            </td>
            <td data-label="Status">
              <span class="status-dot" :class="state(s)"></span>{{ { off: 'Off', ok: 'Up', error: 'Down', new: 'Waiting' }[state(s)] }}
              <div v-if="state(s) === 'error'" class="hint" style="color:var(--red);max-width:260px" :title="s.last_error">
                {{ s.last_error }}<template v-if="s.last_ok_at"> Using the list from {{ ago(s.last_ok_at) }}.</template>
              </div>
            </td>
            <td data-label="Domains">{{ num(s.domain_count) }}</td>
            <td data-label="Last refresh"><span :title="fmt(s.last_ok_at)">{{ ago(s.last_ok_at) }}</span></td>
            <td data-label="Next refresh">{{ nextRefresh(s) }}</td>
            <td class="row-actions">
              <button v-if="auth.isEditor" class="btn btn-sm btn-icon" title="Refresh now" aria-label="Refresh now"
                      :disabled="busy > 0 || !s.enabled" @click="refreshNow(s)"><Icon name="refresh" :size="16" /></button>
              <button v-if="auth.isEditor" class="btn btn-sm btn-icon" title="Edit" aria-label="Edit" @click="open(s)"><Icon name="edit" :size="16" /></button>
              <ActionMenu>
                <button class="menu-item" @click="openHistory(s)">History</button>
                <template v-if="auth.isEditor">
                  <button class="menu-item" @click="toggle(s)">{{ s.enabled ? 'Disable' : 'Enable' }}</button>
                  <div class="menu-divider"></div>
                  <button class="menu-item danger" @click="remove(s)">Delete</button>
                </template>
              </ActionMenu>
            </td>
          </tr>
          <tr v-if="sources.length && !paged.filtered.value.length"><td colspan="7" class="empty">Nothing matches “{{ paged.query.value }}”.</td></tr>
          <tr v-if="!sources.length && !loading"><td colspan="7" class="empty">No sources yet. Add a list by its web address.</td></tr>
        </tbody>
      </table>
    </div>
    <TablePager v-model:page="paged.page.value" :pages="paged.pages.value" :total="paged.filtered.value.length" :size="paged.size" />
  </div>

  <Modal v-if="show" :title="editing ? editing.name : 'Add source'" @close="show = false">
    <div v-if="formError" class="alert alert-error">{{ formError }}</div>
    <div class="form-row"><label>Name</label><input v-model="form.name" placeholder="Hagezi Pro" /></div>
    <div class="form-row"><label>URL</label><input v-model="form.url" placeholder="https://example.com/list.txt" />
      <div class="hint">Must be https and a public address. To import from your own network (http, 10.x.x.x), set LISTS_ALLOW_PRIVATE_SOURCES=true in your .env.</div></div>
    <div class="form-row"><label>Type</label>
      <div class="segmented" role="radiogroup" aria-label="Type">
        <button v-for="o in [['blocklist', 'Blocklist'], ['allowlist', 'Allowlist']]" :key="o[0]" type="button" role="radio"
          :class="{ on: form.type === o[0] }" :aria-checked="form.type === o[0]" @click="form.type = o[0]; onTypeChange()">{{ o[1] }}</button>
      </div>
      <div class="hint">A blocklist source can only go into blocklists, an allowlist source only into allowlists.</div></div>
    <div class="form-row"><label>Format</label>
      <select v-model="form.format"><option v-for="f in formatOptions" :key="f[0]" :value="f[0]">{{ f[1] }}</option></select></div>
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
