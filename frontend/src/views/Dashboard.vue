<script setup>
// The Dashboard is a health view: what needs attention, how the fleet and
// each zone are doing, and the traffic curve. Everything here is read from
// the control plane's own store (one sample per reconcile cycle), so the page
// loads instantly and never waits on a slow server. Per-server detail and the
// top lists live on the Traffic page.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import api from '../api'
import { useAuth } from '../stores/auth'
import { syncActivity, onSyncSettled } from '../syncActivity'
import ZoneBadge from '../components/ZoneBadge.vue'
import SeriesChart from '../components/SeriesChart.vue'

const auth = useAuth()
const stats = ref(null)
const zones = ref([])
const servers = ref([])
const agents = ref([])
const lbs = ref([])
const overview = ref(null)
const attention = ref([])
const series = ref(null)
const range = ref('24h')
const chartZone = ref('')
const starting = ref(false)
// Busy while the drift check we asked for (or any push) is in flight.
const syncing = computed(() => starting.value || syncActivity.busy)
const msg = ref('')
const loading = ref(true)
let timer = null

const SERIES = [
  { key: 'qps', label: 'Queries/s', color: 'var(--chart-queries)' },
  { key: 'bps', label: 'Blocked/s', color: 'var(--chart-blocked)' },
]
const RANGES = [['1h', '1 hour'], ['6h', '6 hours'], ['24h', '24 hours'], ['7d', '7 days'], ['30d', '30 days']]
const RANGE_SECONDS = { '1h': 3600, '6h': 21600, '24h': 86400, '7d': 604800, '30d': 2592000 }

async function loadBase() {
  const [s, z, sv] = await Promise.all([api.get('/stats'), api.get('/zones'), api.get('/servers')])
  stats.value = s.data
  zones.value = z.data
  servers.value = sv.data
  const [a, l, o, att] = await Promise.allSettled([
    api.get('/agents'), api.get('/load-balancers'), api.get('/metrics/overview'), api.get('/metrics/attention'),
  ])
  agents.value = a.status === 'fulfilled' ? a.value.data : []
  lbs.value = l.status === 'fulfilled' ? l.value.data : []
  overview.value = o.status === 'fulfilled' ? o.value.data : null
  attention.value = att.status === 'fulfilled' ? att.value.data : []
}

async function loadSeries() {
  const params = { range: range.value }
  if (chartZone.value) params.zone_id = Number(chartZone.value)
  try { series.value = (await api.get('/metrics/series', { params })).data } catch { series.value = null }
}

async function refresh() {
  try { await Promise.all([loadBase(), loadSeries()]) } finally { loading.value = false }
}

watch([range, chartZone], loadSeries)

// Starts a full drift check in the background; the page refreshes when it settles.
async function syncNow() {
  starting.value = true
  msg.value = ''
  try {
    await api.post('/sync/run')
    msg.value = 'Sync started: every server is being checked and repaired.'
  } catch (e) {
    msg.value = e.response?.data?.detail || 'Sync failed to start'
  } finally {
    starting.value = false
  }
}

let unsubscribe = null
onMounted(async () => {
  unsubscribe = onSyncSettled(() => {
    if (msg.value.startsWith('Sync started')) msg.value = 'Sync complete'
    refresh()
  })
  await refresh()
  timer = setInterval(refresh, 60000)
})
onBeforeUnmount(() => {
  if (timer) clearInterval(timer)
  if (unsubscribe) unsubscribe()
})

// ---- derived ---------------------------------------------------------------
const agentName = (id) => agents.value.find((a) => a.id === id)?.name || null
const zoneTraffic = (zoneId) => overview.value?.zones?.find((z) => z.zone_id === zoneId) || null
function zoneCard(z) {
  const zoneLbs = lbs.value.filter((l) => l.zone_id === z.id)
  const owner = zoneLbs.find((l) => l.keepalived_state?.vip_owner) || null
  const src = owner || zoneLbs[0] || null
  const backends = src?.backends || []
  const t = zoneTraffic(z.id)
  const zoneServers = servers.value.filter((s) => s.zone_id === z.id && s.enabled !== false)
  return {
    traffic: t,
    owner: owner ? (agentName(owner.agent_id) || owner.name) : null,
    balancers: zoneLbs.length,
    mode: zoneLbs[0]?.mode || null,
    backendsUp: backends.filter((b) => b.live?.state === 'up' && !b.live?.drained).length,
    backendsTotal: backends.length,
    servers: zoneServers.length,
    serversOnline: zoneServers.filter((s) => s.status === 'online').length,
  }
}
const num = (n) => (n == null ? '—' : Number(n).toLocaleString())
const fixed = (n, d = 1) => (n == null ? '—' : Number(n).toFixed(d))
function fmt(d) { return d ? new Date(d).toLocaleString() : '—' }
function ago(d) {
  if (!d) return '—'
  const s = Math.max(0, (Date.now() - new Date(d).getTime()) / 1000)
  return s < 90 ? `${Math.round(s)} s ago` : s < 5400 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`
}
const critical = computed(() => attention.value.filter((i) => i.severity === 'critical').length)
const warnings = computed(() => attention.value.filter((i) => i.severity === 'warning').length)
const statusKind = computed(() => (critical.value ? 'critical' : warnings.value ? 'warning' : 'ok'))
const statusTitle = computed(() => {
  if (critical.value) return `${critical.value} critical issue${critical.value === 1 ? '' : 's'}`
  if (warnings.value) return `${warnings.value} warning${warnings.value === 1 ? '' : 's'}`
  return 'All clear'
})
const statusSub = computed(() => (attention.value.length
  ? 'Details below'
  : `${stats.value?.servers_online ?? 0} of ${stats.value?.servers ?? 0} servers reporting`))
const tileTone = (t) => (!t.of ? 'idle' : t.value === t.of ? 'ok' : 'bad')
const tiles = computed(() => {
  const s = stats.value || {}
  const list = [
    { label: 'Servers online', value: s.servers_online ?? 0, of: s.servers ?? 0, link: '/servers' },
    { label: 'Servers in sync', value: s.servers_in_sync ?? 0, of: s.servers ?? 0, link: '/servers' },
  ]
  if (s.agents != null) list.push({ label: 'Hosts online', value: s.agents_online ?? 0, of: s.agents, link: '/hosts' })
  if (s.load_balancers != null) list.push({ label: 'Balancers in sync', value: s.load_balancers_in_sync ?? 0, of: s.load_balancers, link: '/load-balancers' })
  return list
})
</script>

<template>
  <div class="topbar">
    <h1>Dashboard</h1>
    <div class="flex" style="gap:10px;align-items:center">
      <span v-if="stats" class="muted" :title="fmt(stats.last_sync)">Last sync {{ ago(stats.last_sync) }}</span>
      <button v-if="auth.isEditor" class="btn btn-primary" :disabled="syncing" @click="syncNow">
        <span v-if="syncing" class="spinner"></span>
        <span>Sync now</span>
      </button>
    </div>
  </div>
  <div class="content dash" v-if="stats">
    <div v-if="msg" class="alert alert-success">{{ msg }}</div>

    <!-- Fleet health: one strip, problems first -->
    <section class="card health" aria-label="Fleet health">
      <div class="health-status" :class="statusKind">
        <span class="status-dot" aria-hidden="true"></span>
        <div>
          <div class="health-title">{{ statusTitle }}</div>
          <div class="health-sub">{{ statusSub }}</div>
        </div>
      </div>
      <div class="health-metrics">
        <router-link v-for="t in tiles" :key="t.label" :to="t.link" class="metric">
          <span class="metric-value" :class="tileTone(t)">{{ t.value }}<small>/{{ t.of }}</small></span>
          <span class="metric-label">{{ t.label }}</span>
        </router-link>
        <div class="metric">
          <span class="metric-value">{{ overview?.fleet?.qps == null ? '—' : fixed(overview.fleet.qps) }}</span>
          <span class="metric-label">Queries/s now</span>
        </div>
        <div class="metric">
          <span class="metric-value">{{ overview?.fleet ? overview.fleet.blocked_pct + '%' : '—' }}</span>
          <span class="metric-label">Blocked, last 24 h</span>
        </div>
      </div>
    </section>

    <!-- Needs attention: only when there is something to act on -->
    <section v-if="attention.length" class="card attention" :class="critical ? 'has-critical' : 'has-warning'" aria-label="Needs attention">
      <div class="card-header">
        <h2>Needs attention</h2>
        <span class="muted">{{ critical }} critical, {{ warnings }} warning{{ warnings === 1 ? '' : 's' }}</span>
      </div>
      <div class="attention-list">
        <router-link v-for="(i, idx) in attention" :key="idx" :to="i.link" class="attention-item">
          <span class="sev-dot" :class="i.severity"></span>
          <span class="attention-kind">{{ i.kind.replace('_', ' ') }}</span>
          <strong>{{ i.name }}</strong>
          <span class="attention-msg">{{ i.message }}</span>
        </router-link>
      </div>
    </section>

    <!-- Zones as rows -->
    <section v-if="zones.length" class="card">
      <div class="card-header">
        <h2>Zones</h2>
        <router-link class="muted" to="/zones">Manage zones</router-link>
      </div>
      <table class="zone-table">
        <thead>
          <tr>
            <th>Zone</th><th>Virtual IPs</th><th>VIP owner</th><th>Servers</th><th>Backends</th>
            <th class="num">Queries/s</th><th class="num">Blocked, 24 h</th><th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="z in zones" :key="z.id">
            <td>
              <div class="zone-name">
                <ZoneBadge :id="z.id" :label="z.name" />
                <span v-if="zoneCard(z).mode" class="badge" :class="'mode-' + zoneCard(z).mode">{{ zoneCard(z).mode }}</span>
              </div>
            </td>
            <td>
              <div v-if="z.vip" class="mono vip-line"><span class="fam">v4</span>{{ z.vip }}</div>
              <div v-if="z.vip6" class="mono vip-line"><span class="fam">v6</span>{{ z.vip6 }}</div>
              <span v-if="!z.vip && !z.vip6" class="muted">None</span>
            </td>
            <td>
              <template v-if="z.vip || z.vip6">
                <strong v-if="zoneCard(z).owner">{{ zoneCard(z).owner }}</strong>
                <span v-else-if="!zoneCard(z).balancers" class="tone-amber">No balancer</span>
                <span v-else class="tone-red">No owner</span>
              </template>
              <span v-else class="muted">—</span>
            </td>
            <td :class="zoneCard(z).servers && zoneCard(z).serversOnline < zoneCard(z).servers ? 'tone-amber' : ''">
              {{ zoneCard(z).serversOnline }} / {{ zoneCard(z).servers }}
            </td>
            <td>
              <span v-if="zoneCard(z).balancers" :class="zoneCard(z).backendsTotal && zoneCard(z).backendsUp < zoneCard(z).backendsTotal ? 'tone-amber' : ''">{{ zoneCard(z).backendsUp }} / {{ zoneCard(z).backendsTotal }}</span>
              <span v-else class="muted">—</span>
            </td>
            <td class="num">{{ zoneCard(z).traffic?.qps == null ? '—' : fixed(zoneCard(z).traffic.qps) }}</td>
            <td class="num">{{ zoneCard(z).traffic ? zoneCard(z).traffic.blocked_pct + '%' : '—' }}</td>
            <td>
              <div class="row-actions">
                <router-link class="btn btn-sm" :to="{ path: '/traffic', query: { zone: z.id } }">Traffic</router-link>
                <router-link v-if="z.vip || z.vip6" class="btn btn-sm" to="/load-balancers">Balancers</router-link>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </section>
    <section v-else class="card">
      <div class="empty">
        No zones yet. <router-link to="/zones">Create a zone</router-link> to group servers, records and a shared virtual IP.
      </div>
    </section>

    <!-- Traffic -->
    <section class="card">
      <div class="card-header">
        <h2>Traffic</h2>
        <div class="filters">
          <select v-model="chartZone" aria-label="Zone">
            <option value="">All zones</option>
            <option v-for="z in zones" :key="z.id" :value="String(z.id)">{{ z.name }}</option>
          </select>
          <select v-model="range" aria-label="Time range">
            <option v-for="[v, l] in RANGES" :key="v" :value="v">{{ l }}</option>
          </select>
          <router-link class="muted" to="/traffic">Top domains and clients</router-link>
        </div>
      </div>
      <div class="chart-wrap">
        <SeriesChart :points="series?.points || []" :series="SERIES" :range-seconds="RANGE_SECONDS[range]" :height="320" />
        <div class="hint" style="margin-top:8px">
          Fleet-wide, summed over {{ series?.entities ?? 0 }} server{{ series?.entities === 1 ? '' : 's' }}, one point per {{ series ? (series.step_s >= 3600 ? series.step_s / 3600 + ' h' : series.step_s / 60 + ' min') : '…' }}.
          <span v-if="overview?.as_of">Latest sample {{ ago(overview.as_of) }}.</span>
        </div>
      </div>
    </section>
  </div>
  <div v-else-if="!loading" class="content"><div class="empty">Could not load the dashboard.</div></div>
</template>
