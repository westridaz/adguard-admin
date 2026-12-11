<script setup>
import ListsNav from '../components/ListsNav.vue'
// Domains: find out where a domain comes from, see what a source or list holds,
// export it, and ask the servers what they do with a name.
import { ref, computed, onMounted } from 'vue'
import api from '../api'

const num = (n) => Number(n || 0).toLocaleString()
const sources = ref([])
const lists = ref([])
const error = ref('')

// ---- find a domain ----
const query = ref('')
const result = ref(null)
const finding = ref(false)
const checks = ref(null)
const checking = ref(false)

async function find() {
  const q = query.value.trim()
  if (!q) return
  error.value = ''; checks.value = null; finding.value = true
  try { result.value = (await api.get('/lists/domains/lookup', { params: { q } })).data }
  catch (e) { result.value = null; error.value = e.response?.data?.detail || 'Lookup failed' } finally { finding.value = false }
}
async function checkServers() {
  if (!result.value) return
  checking.value = true; error.value = ''
  try { checks.value = (await api.post('/lists/domains/check', { domain: result.value.domain })).data.servers }
  catch (e) { error.value = e.response?.data?.detail || 'Check failed' } finally { checking.value = false }
}
const reasonText = (r) => ({
  NotFilteredNotFound: 'Not filtered', NotFilteredWhiteList: 'Allowed by an allow rule', FilteredBlackList: 'Blocked by a blocklist',
  FilteredBlockedService: 'Blocked as a service', FilteredSafeBrowsing: 'Blocked by safe browsing', FilteredParental: 'Blocked by parental control',
  FilteredSafeSearch: 'Safe search rewrite', Rewrite: 'Answered by a record', RewriteEtcHosts: 'Answered by a hosts entry',
  FilteredInvalid: 'Blocked (invalid)',
}[r] || r || 'No answer')
const blocked = (r) => /^Filtered/.test(r || '')

// ---- browse ----
const pick = ref('')
const filter = ref('')
const page = ref({ total: 0, offset: 0, domains: [] })
const browsing = ref(false)
const LIMIT = 100
const target = computed(() => {
  const [kind, id] = pick.value.split(':')
  return kind && id ? { [kind === 's' ? 'source_id' : 'list_id']: Number(id) } : null
})

async function browse(offset = 0) {
  if (!target.value) { page.value = { total: 0, offset: 0, domains: [] }; return }
  browsing.value = true; error.value = ''
  try { page.value = (await api.get('/lists/domains/browse', { params: { ...target.value, q: filter.value, offset, limit: LIMIT } })).data }
  catch (e) { error.value = e.response?.data?.detail || 'Could not read the domains' } finally { browsing.value = false }
}
let t = null
function onFilter() { clearTimeout(t); t = setTimeout(() => browse(0), 300) }

async function exportCsv() {
  if (!target.value) return
  try {
    const r = await api.get('/lists/domains/export', { params: target.value, responseType: 'blob' })
    const cd = r.headers['content-disposition'] || ''
    const name = (cd.match(/filename="([^"]+)"/) || [])[1] || 'domains.csv'
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { error.value = 'Export failed' }
}

onMounted(async () => {
  try {
    sources.value = (await api.get('/lists/sources')).data
    lists.value = (await api.get('/lists')).data
  } catch (e) { error.value = e.response?.data?.detail || 'Could not load' }
})
</script>

<template>
  <ListsNav />
  <div class="topbar"><h1>Domains</h1></div>
  <div class="content">
    <div v-if="error" class="alert alert-error" @click="error = ''">{{ error }}</div>

    <div class="card">
      <div class="card-header"><h2>Find a domain</h2><span class="muted">Paste a domain, a link or a rule.</span></div>
      <div class="card-body">
        <form class="flex" style="gap:8px;flex-wrap:wrap" @submit.prevent="find">
          <input v-model="query" placeholder="example.com" style="flex:1 1 260px" aria-label="Domain" />
          <button class="btn btn-primary" type="submit" :disabled="finding || !query.trim()">{{ finding ? 'Looking…' : 'Find' }}</button>
        </form>

        <template v-if="result">
          <h3 style="margin:18px 0 6px">{{ result.domain }}</h3>
          <p v-if="!result.sources.length && !result.local.length" class="muted" style="margin:0">
            Not in any source or in your own domains.
          </p>

          <template v-if="result.sources.length">
            <div class="muted" style="margin:10px 0 4px">Sources that contain it</div>
            <table class="stack">
              <thead><tr><th>Source</th><th>Type</th><th>Match</th></tr></thead>
              <tbody>
                <tr v-for="s in result.sources" :key="s.id">
                  <td data-label="Source"><strong>{{ s.name }}</strong><span v-if="!s.enabled" class="muted"> (off)</span></td>
                  <td data-label="Type"><span class="badge" :class="s.role === 'allowlist' ? 'synced' : 'drift'">{{ s.role === 'allowlist' ? 'allow' : 'block' }}</span></td>
                  <td data-label="Match">
                    <span v-if="s.match === 'exact'">Listed</span>
                    <span v-else>Covered by <span class="mono">{{ s.matched }}</span></span>
                  </td>
                </tr>
              </tbody>
            </table>
          </template>

          <template v-if="result.local.length">
            <div class="muted" style="margin:14px 0 4px">In my own domains</div>
            <div v-for="e in result.local" :key="e.id">
              <span class="badge" :class="e.kind === 'allowlist' ? 'synced' : 'drift'">{{ e.kind === 'allowlist' ? 'allow' : 'block' }}</span>
              <span class="mono"> {{ e.domain }}</span><span v-if="e.match === 'parent'" class="muted"> (covers this name)</span>
            </div>
          </template>

          <template v-if="result.lists.length">
            <div class="muted" style="margin:14px 0 4px">Lists that end up with it</div>
            <table class="stack">
              <thead><tr><th>List</th><th>Type</th><th>Used</th><th>Through</th></tr></thead>
              <tbody>
                <tr v-for="l in result.lists" :key="l.id">
                  <td data-label="List"><strong>{{ l.name }}</strong></td>
                  <td data-label="Type"><span class="badge" :class="l.kind === 'allowlist' ? 'synced' : 'drift'">{{ l.kind === 'allowlist' ? 'allow' : 'block' }}</span></td>
                  <td data-label="Used"><span v-if="l.enabled">{{ l.scope === 'global' ? 'All servers' : l.scope === 'zone' ? 'Some zones' : 'One server' }}</span><span v-else class="muted">Not used</span></td>
                  <td data-label="Through" class="muted">{{ [...l.via, ...(l.own ? ['my domains'] : [])].join(', ') }}</td>
                </tr>
              </tbody>
            </table>
          </template>

          <div style="margin-top:16px">
            <button class="btn" :disabled="checking" @click="checkServers">{{ checking ? 'Asking servers…' : 'Check on my servers' }}</button>
            <span class="muted" style="margin-left:8px">Asks each server what it does with this name right now.</span>
          </div>
          <table v-if="checks" class="stack" style="margin-top:10px">
            <thead><tr><th>Server</th><th>Result</th><th>Rule</th></tr></thead>
            <tbody>
              <tr v-for="s in checks" :key="s.id">
                <td data-label="Server"><strong>{{ s.name }}</strong></td>
                <td v-if="s.error" data-label="Result" colspan="2" class="muted">Could not ask: {{ s.error }}</td>
                <template v-else>
                  <td data-label="Result"><span class="badge" :class="blocked(s.reason) ? 'drift' : 'synced'">{{ reasonText(s.reason) }}</span></td>
                  <td data-label="Rule" class="mono muted">{{ s.rule || '—' }}</td>
                </template>
              </tr>
              <tr v-if="!checks.length"><td colspan="3" class="muted">No servers are enabled.</td></tr>
            </tbody>
          </table>
        </template>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="card-header"><h2>Browse</h2><span class="muted">See what a source or a list holds.</span></div>
      <div class="card-body">
        <div class="flex" style="gap:8px;flex-wrap:wrap;align-items:center">
          <select v-model="pick" style="flex:1 1 240px" aria-label="Source or list" @change="filter = ''; browse(0)">
            <option value="">Choose a source or list…</option>
            <optgroup label="Lists">
              <option v-for="l in lists" :key="'l' + l.id" :value="'l:' + l.id">{{ l.name }} ({{ l.kind === 'allowlist' ? 'allow' : 'block' }})</option>
            </optgroup>
            <optgroup label="Sources">
              <option v-for="s in sources" :key="'s' + s.id" :value="'s:' + s.id">{{ s.name }} ({{ s.role === 'allowlist' ? 'allow' : 'block' }})</option>
            </optgroup>
          </select>
          <input v-model="filter" :disabled="!target" placeholder="Filter, for example paypal" style="flex:1 1 200px" aria-label="Filter" @input="onFilter" />
          <button class="btn" :disabled="!target" @click="exportCsv">Export CSV</button>
        </div>

        <template v-if="target">
          <p class="muted" style="margin:12px 0 6px">
            {{ browsing ? 'Reading…' : `${num(page.total)} ${filter.trim() ? 'matching ' : ''}domains` }}
          </p>
          <div v-if="page.domains.length" class="domain-grid">
            <span v-for="d in page.domains" :key="d" class="mono">{{ d }}</span>
          </div>
          <div v-if="page.total > LIMIT" class="flex" style="gap:8px;margin-top:12px;align-items:center">
            <button class="btn btn-sm" :disabled="page.offset === 0 || browsing" @click="browse(Math.max(0, page.offset - LIMIT))">Previous</button>
            <span class="muted">{{ num(page.offset + 1) }}–{{ num(Math.min(page.total, page.offset + LIMIT)) }} of {{ num(page.total) }}</span>
            <button class="btn btn-sm" :disabled="page.offset + LIMIT >= page.total || browsing" @click="browse(page.offset + LIMIT)">Next</button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
