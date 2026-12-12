<script setup>
import ListsNav from '../components/ListsNav.vue'
// Domains: find out where a domain comes from, see what a source or list holds,
// export it, and ask the servers what they do with a name.
import { ref, computed, onMounted } from 'vue'
import api from '../api'
import { t, localeTag } from '../i18n'

const num = (n) => Number(n || 0).toLocaleString(localeTag())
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
  catch (e) { result.value = null; error.value = e.response?.data?.detail || t('Lookup failed') } finally { finding.value = false }
}
async function checkServers() {
  if (!result.value) return
  checking.value = true; error.value = ''
  try { checks.value = (await api.post('/lists/domains/check', { domain: result.value.domain })).data.servers }
  catch (e) { error.value = e.response?.data?.detail || t('Check failed') } finally { checking.value = false }
}
const reasonText = (r) => ({
  NotFilteredNotFound: t('Not filtered'), NotFilteredWhiteList: t('Allowed by an allow rule'), FilteredBlackList: t('Blocked by a blocklist'),
  FilteredBlockedService: t('Blocked as a service'), FilteredSafeBrowsing: t('Blocked by safe browsing'), FilteredParental: t('Blocked by parental control'),
  FilteredSafeSearch: t('Safe search rewrite'), Rewrite: t('Answered by a record'), RewriteEtcHosts: t('Answered by a hosts entry'),
  FilteredInvalid: t('Blocked (invalid)'),
}[r] || r || t('No answer'))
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
  catch (e) { error.value = e.response?.data?.detail || t('Could not read the domains') } finally { browsing.value = false }
}
let debounce = null
function onFilter() { clearTimeout(debounce); debounce = setTimeout(() => browse(0), 300) }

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
  } catch (e) { error.value = t('Export failed') }
}

onMounted(async () => {
  try {
    sources.value = (await api.get('/lists/sources')).data
    lists.value = (await api.get('/lists')).data
  } catch (e) { error.value = e.response?.data?.detail || t('Could not load') }
})
</script>

<template>
  <ListsNav />
  <div class="topbar"><h1>{{ t('Domains') }}</h1></div>
  <div class="content">
    <div v-if="error" class="alert alert-error" @click="error = ''">{{ error }}</div>

    <div class="card">
      <div class="card-header"><h2>{{ t('Find a domain') }}</h2><span class="muted">{{ t('Paste a domain, a link or a rule.') }}</span></div>
      <div class="card-body">
        <form class="flex" style="gap:8px;flex-wrap:wrap" @submit.prevent="find">
          <input v-model="query" placeholder="example.com" style="flex:1 1 260px" :aria-label="t('Domain')" />
          <button class="btn btn-primary" type="submit" :disabled="finding || !query.trim()">{{ finding ? t('Looking…') : t('Find') }}</button>
        </form>

        <template v-if="result">
          <h3 style="margin:18px 0 6px">{{ result.domain }}</h3>
          <p v-if="!result.sources.length && !result.local.length" class="muted" style="margin:0">
            {{ t('Not in any source or in your own domains.') }}
          </p>

          <template v-if="result.sources.length">
            <div class="muted" style="margin:10px 0 4px">{{ t('Sources that contain it') }}</div>
            <table class="stack">
              <thead><tr><th>{{ t('Source') }}</th><th>{{ t('Type') }}</th><th>{{ t('Match') }}</th></tr></thead>
              <tbody>
                <tr v-for="s in result.sources" :key="s.id">
                  <td :data-label="t('Source')"><strong>{{ s.name }}</strong><span v-if="!s.enabled" class="muted"> ({{ t('off') }})</span></td>
                  <td :data-label="t('Type')"><span class="badge" :class="s.role === 'allowlist' ? 'synced' : 'drift'">{{ s.role === 'allowlist' ? t('allow') : t('block') }}</span></td>
                  <td :data-label="t('Match')">
                    <span v-if="s.match === 'exact'">{{ t('Listed') }}</span>
                    <span v-else>{{ t('Covered by') }} <span class="mono">{{ s.matched }}</span></span>
                  </td>
                </tr>
              </tbody>
            </table>
          </template>

          <template v-if="result.local.length">
            <div class="muted" style="margin:14px 0 4px">{{ t('In my own domains') }}</div>
            <div v-for="e in result.local" :key="e.id">
              <span class="badge" :class="e.kind === 'allowlist' ? 'synced' : 'drift'">{{ e.kind === 'allowlist' ? t('allow') : t('block') }}</span>
              <span class="mono"> {{ e.domain }}</span><span v-if="e.match === 'parent'" class="muted"> ({{ t('covers this name') }})</span>
            </div>
          </template>

          <template v-if="result.lists.length">
            <div class="muted" style="margin:14px 0 4px">{{ t('Lists that end up with it') }}</div>
            <table class="stack">
              <thead><tr><th>{{ t('List') }}</th><th>{{ t('Type') }}</th><th>{{ t('Used') }}</th><th>{{ t('Through') }}</th></tr></thead>
              <tbody>
                <tr v-for="l in result.lists" :key="l.id">
                  <td :data-label="t('List')"><strong>{{ l.name }}</strong></td>
                  <td :data-label="t('Type')"><span class="badge" :class="l.kind === 'allowlist' ? 'synced' : 'drift'">{{ l.kind === 'allowlist' ? t('allow') : t('block') }}</span></td>
                  <td :data-label="t('Used')"><span v-if="l.enabled">{{ l.scope === 'global' ? t('All servers') : l.scope === 'zone' ? t('Some zones') : t('One server') }}</span><span v-else class="muted">{{ t('Not used') }}</span></td>
                  <td :data-label="t('Through')" class="muted">{{ [...l.via, ...(l.own ? [t('my domains')] : [])].join(', ') }}</td>
                </tr>
              </tbody>
            </table>
          </template>

          <div style="margin-top:16px">
            <button class="btn" :disabled="checking" @click="checkServers">{{ checking ? t('Asking servers…') : t('Check on my servers') }}</button>
            <span class="muted" style="margin-left:8px">{{ t('Asks each server what it does with this name right now.') }}</span>
          </div>
          <table v-if="checks" class="stack" style="margin-top:10px">
            <thead><tr><th>{{ t('Server') }}</th><th>{{ t('Result') }}</th><th>{{ t('Rule') }}</th></tr></thead>
            <tbody>
              <tr v-for="s in checks" :key="s.id">
                <td :data-label="t('Server')"><strong>{{ s.name }}</strong></td>
                <td v-if="s.error" :data-label="t('Result')" colspan="2" class="muted">{{ t('Could not ask: {why}', { why: s.error }) }}</td>
                <template v-else>
                  <td :data-label="t('Result')"><span class="badge" :class="blocked(s.reason) ? 'drift' : 'synced'">{{ reasonText(s.reason) }}</span></td>
                  <td :data-label="t('Rule')" class="mono muted">{{ s.rule || '—' }}</td>
                </template>
              </tr>
              <tr v-if="!checks.length"><td colspan="3" class="muted">{{ t('No servers are enabled.') }}</td></tr>
            </tbody>
          </table>
        </template>
      </div>
    </div>

    <div class="card" style="margin-top:18px">
      <div class="card-header"><h2>{{ t('Browse') }}</h2><span class="muted">{{ t('See what a source or a list holds.') }}</span></div>
      <div class="card-body">
        <div class="flex" style="gap:8px;flex-wrap:wrap;align-items:center">
          <select v-model="pick" style="flex:1 1 240px" :aria-label="t('Source or list')" @change="filter = ''; browse(0)">
            <option value="">{{ t('Choose a source or list…') }}</option>
            <optgroup :label="t('Lists')">
              <option v-for="l in lists" :key="'l' + l.id" :value="'l:' + l.id">{{ l.name }} ({{ l.kind === 'allowlist' ? t('allow') : t('block') }})</option>
            </optgroup>
            <optgroup :label="t('Sources')">
              <option v-for="s in sources" :key="'s' + s.id" :value="'s:' + s.id">{{ s.name }} ({{ s.role === 'allowlist' ? t('allow') : t('block') }})</option>
            </optgroup>
          </select>
          <input v-model="filter" :disabled="!target" :placeholder="t('Filter, for example paypal')" style="flex:1 1 200px" :aria-label="t('Filter')" @input="onFilter" />
          <button class="btn" :disabled="!target" @click="exportCsv">{{ t('Export CSV') }}</button>
        </div>

        <template v-if="target">
          <p class="muted" style="margin:12px 0 6px">
            {{ browsing ? t('Reading…') : (filter.trim() ? t('{n} matching domains', { n: num(page.total) }) : t('{n} domains', { n: num(page.total) })) }}
          </p>
          <div v-if="page.domains.length" class="domain-grid">
            <span v-for="d in page.domains" :key="d" class="mono">{{ d }}</span>
          </div>
          <div v-if="page.total > LIMIT" class="flex" style="gap:8px;margin-top:12px;align-items:center">
            <button class="btn btn-sm" :disabled="page.offset === 0 || browsing" @click="browse(Math.max(0, page.offset - LIMIT))">{{ t('Previous') }}</button>
            <span class="muted">{{ t('{from}–{to} of {total}', { from: num(page.offset + 1), to: num(Math.min(page.total, page.offset + LIMIT)), total: num(page.total) }) }}</span>
            <button class="btn btn-sm" :disabled="page.offset + LIMIT >= page.total || browsing" @click="browse(page.offset + LIMIT)">{{ t('Next') }}</button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>
