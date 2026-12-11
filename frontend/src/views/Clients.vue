<script setup>
// Persistent clients: devices or groups with their own filtering, kept the
// same on every server in their scope. Matched on the server by name.
import { computed, onMounted, ref } from 'vue'
import api from '../api'
import { useAuth } from '../stores/auth'
import Modal from '../components/Modal.vue'
import ZonePicker from '../components/ZonePicker.vue'
import ZoneBadge from '../components/ZoneBadge.vue'

const auth = useAuth()
const clients = ref([])
const zones = ref([])
const servers = ref([])
const showModal = ref(false)
const editing = ref(null)
const form = ref({})
const error = ref('')
const search = ref('')

const zoneName = (id) => zones.value.find((z) => z.id === id)?.name || `#${id}`
const serverName = (id) => servers.value.find((s) => s.id === id)?.name || '—'
const syncing = computed(() => servers.value.filter((s) => s.manage_clients).length)

const filtered = computed(() => clients.value.filter((c) =>
  !search.value || `${c.name} ${(c.ids || []).join(' ')} ${(c.tags || []).join(' ')}`.toLowerCase().includes(search.value.toLowerCase())))

async function load() {
  const [c, z, s] = await Promise.all([api.get('/clients'), api.get('/zones'), api.get('/servers')])
  clients.value = c.data
  zones.value = z.data
  servers.value = s.data
}

const lines = (a) => (a || []).join('\n')
const toList = (t) => String(t || '').split(/[\n,]+/).map((x) => x.trim()).filter(Boolean)

function blank() {
  return {
    name: '', ids: '', tags: '', scope: 'global', zone_ids: [], server_id: null, enabled: true,
    use_global_settings: true, filtering_enabled: true, parental_enabled: false, safebrowsing_enabled: false,
    safesearch_enabled: false, use_global_blocked_services: true, blocked_services: '', upstreams: '',
    ignore_querylog: false, ignore_statistics: false, description: '',
  }
}
function openCreate() {
  editing.value = null
  form.value = blank()
  error.value = ''
  showModal.value = true
}
function openEdit(c) {
  editing.value = c
  form.value = {
    ...blank(), ...c, ids: lines(c.ids), tags: (c.tags || []).join(', '), zone_ids: [...(c.zone_ids || [])],
    blocked_services: lines(c.blocked_services), upstreams: lines(c.upstreams), description: c.description || '',
  }
  error.value = ''
  showModal.value = true
}

async function save() {
  error.value = ''
  const f = form.value
  const payload = {
    name: f.name, ids: toList(f.ids), tags: toList(f.tags), scope: f.scope,
    zone_ids: f.scope === 'zone' ? f.zone_ids : [], server_id: f.scope === 'server' ? f.server_id : null,
    enabled: f.enabled, use_global_settings: f.use_global_settings, filtering_enabled: f.filtering_enabled,
    parental_enabled: f.parental_enabled, safebrowsing_enabled: f.safebrowsing_enabled,
    safesearch_enabled: f.safesearch_enabled, use_global_blocked_services: f.use_global_blocked_services,
    blocked_services: toList(f.blocked_services), upstreams: toList(f.upstreams),
    ignore_querylog: f.ignore_querylog, ignore_statistics: f.ignore_statistics,
    description: f.description || null,
  }
  try {
    if (editing.value) await api.put(`/clients/${editing.value.id}`, payload)
    else await api.post('/clients', payload)
    showModal.value = false
    await load()
  } catch (e) {
    const d = e.response?.data?.detail
    error.value = Array.isArray(d) ? d.map((x) => `${(x.loc || []).slice(-1)[0]}: ${x.msg}`).join('; ') : (d || 'Save failed')
  }
}

async function toggle(c) {
  await api.put(`/clients/${c.id}`, { ...c, enabled: !c.enabled })
  await load()
}
async function remove(c) {
  if (!confirm(`Delete the client “${c.name}”? It is also removed from the servers it was synced to.`)) return
  await api.delete(`/clients/${c.id}`)
  await load()
}

function summary(c) {
  if (c.use_global_settings) return 'Uses the global settings'
  const on = []
  if (c.filtering_enabled) on.push('filtering')
  if (c.parental_enabled) on.push('parental')
  if (c.safebrowsing_enabled) on.push('safe browsing')
  if (c.safesearch_enabled) on.push('safe search')
  return on.length ? 'Own settings: ' + on.join(', ') : 'Own settings: no filtering'
}

onMounted(load)
</script>

<template>
  <div class="topbar">
    <div>
      <h1>Clients</h1>
      <div class="subtitle">Devices and groups with their own filtering, the same on every server in their scope.</div>
    </div>
    <button v-if="auth.isEditor" class="btn btn-primary" @click="openCreate">+ Add client</button>
  </div>
  <div class="content">
    <div v-if="!syncing" class="alert alert-info">
      No server has <strong>Clients</strong> switched on yet, so nothing is synced. Turn it on in a server's edit form
      on the <router-link to="/servers">Servers</router-link> page.
    </div>
    <div class="toolbar">
      <div class="filters">
        <input v-model="search" placeholder="Search name, address or tag…" style="min-width:260px" />
      </div>
      <span class="muted">{{ filtered.length }} of {{ clients.length }}</span>
    </div>
    <div class="card">
      <table>
        <thead><tr><th>Name</th><th>Identifiers</th><th>Filtering</th><th>Scope</th><th>Enabled</th><th></th></tr></thead>
        <tbody>
          <tr v-for="c in filtered" :key="c.id">
            <td>
              <strong>{{ c.name }}</strong>
              <div v-if="c.description" class="muted">{{ c.description }}</div>
              <div v-if="(c.tags || []).length" class="badges"><span v-for="t in c.tags" :key="t" class="badge global">{{ t }}</span></div>
            </td>
            <td class="mono"><div v-for="i in c.ids" :key="i">{{ i }}</div></td>
            <td>
              {{ summary(c) }}
              <div v-if="!c.use_global_blocked_services" class="muted">{{ (c.blocked_services || []).length }} blocked service(s)</div>
            </td>
            <td>
              <span v-if="c.scope === 'global'" class="badge global">global</span>
              <span v-else-if="c.scope === 'server'" class="badge zone">{{ serverName(c.server_id) }}</span>
              <span v-else class="zone-pills"><ZoneBadge v-for="id in c.zone_ids" :key="id" :id="id" :label="zoneName(id)" /></span>
            </td>
            <td>
              <span v-if="c.enabled" class="badge synced">on</span>
              <span v-else class="badge offline">off</span>
            </td>
            <td class="row-actions" v-if="auth.isEditor">
              <button class="btn btn-sm" @click="toggle(c)">{{ c.enabled ? 'Disable' : 'Enable' }}</button>
              <button class="btn btn-sm" @click="openEdit(c)">Edit</button>
              <button class="btn btn-sm btn-danger" @click="remove(c)">Delete</button>
            </td>
            <td v-else></td>
          </tr>
          <tr v-if="!filtered.length"><td colspan="6" class="empty">No clients yet. Add one to give a device its own filtering on every server.</td></tr>
        </tbody>
      </table>
    </div>
  </div>

  <Modal v-if="showModal" :title="editing ? 'Edit client' : 'Add client'" @close="showModal = false">
    <div v-if="error" class="alert alert-error">{{ error }}</div>
    <div class="form-row">
      <label>Name</label>
      <input v-model="form.name" placeholder="Living room TV" />
      <div class="hint">Servers match this client by name.</div>
    </div>
    <div class="form-row">
      <label>Identifiers</label>
      <textarea v-model="form.ids" rows="3" spellcheck="false" placeholder="192.168.1.20&#10;aa:bb:cc:dd:ee:ff&#10;192.168.5.0/24"></textarea>
      <div class="hint">IP addresses, CIDR ranges, MAC addresses or ClientIDs, one per line.</div>
    </div>
    <div class="form-row">
      <label>Tags</label>
      <input v-model="form.tags" placeholder="device_tv, os_android" />
    </div>
    <div class="form-row">
      <label>Scope</label>
      <select v-model="form.scope">
        <option value="global">Global — every server</option>
        <option value="zone">Zone — servers in selected zones</option>
        <option value="server">Server — one server</option>
      </select>
    </div>
    <div class="form-row" v-if="form.scope === 'zone'">
      <label>Zones</label>
      <ZonePicker v-model="form.zone_ids" :zones="zones" />
    </div>
    <div class="form-row" v-if="form.scope === 'server'">
      <label>Server</label>
      <select v-model="form.server_id">
        <option :value="null" disabled>Select a server…</option>
        <option v-for="s in servers" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
    </div>

    <div class="form-row checkbox-row">
      <input type="checkbox" id="c-global" v-model="form.use_global_settings" />
      <label for="c-global" style="margin:0">Use the server's global filtering settings</label>
    </div>
    <template v-if="!form.use_global_settings">
      <div class="form-row checkbox-row" style="margin-bottom:4px">
        <input type="checkbox" id="c-filter" v-model="form.filtering_enabled" />
        <label for="c-filter" style="margin:0">Filtering</label>
      </div>
      <div class="form-row checkbox-row" style="margin-bottom:4px">
        <input type="checkbox" id="c-parental" v-model="form.parental_enabled" />
        <label for="c-parental" style="margin:0">Parental control</label>
      </div>
      <div class="form-row checkbox-row" style="margin-bottom:4px">
        <input type="checkbox" id="c-safe" v-model="form.safebrowsing_enabled" />
        <label for="c-safe" style="margin:0">Safe Browsing</label>
      </div>
      <div class="form-row checkbox-row">
        <input type="checkbox" id="c-ss" v-model="form.safesearch_enabled" />
        <label for="c-ss" style="margin:0">Safe Search</label>
      </div>
    </template>
    <div class="form-row checkbox-row">
      <input type="checkbox" id="c-gbs" v-model="form.use_global_blocked_services" />
      <label for="c-gbs" style="margin:0">Use the server's global blocked services</label>
    </div>
    <div class="form-row" v-if="!form.use_global_blocked_services">
      <label>Blocked services for this client</label>
      <textarea v-model="form.blocked_services" rows="3" spellcheck="false" placeholder="youtube&#10;tiktok"></textarea>
      <div class="hint">Service IDs as AdGuard names them, one per line. They are the same IDs the Filtering page lists.</div>
    </div>
    <div class="form-row">
      <label>Own upstream servers</label>
      <textarea v-model="form.upstreams" rows="2" spellcheck="false" placeholder="Optional, one per line"></textarea>
    </div>
    <div class="form-row checkbox-row" style="margin-bottom:4px">
      <input type="checkbox" id="c-iql" v-model="form.ignore_querylog" />
      <label for="c-iql" style="margin:0">Keep out of the query log</label>
    </div>
    <div class="form-row checkbox-row">
      <input type="checkbox" id="c-ist" v-model="form.ignore_statistics" />
      <label for="c-ist" style="margin:0">Keep out of the statistics</label>
    </div>
    <div class="form-row">
      <label>Description</label>
      <input v-model="form.description" placeholder="Optional" />
    </div>
    <div class="form-row checkbox-row">
      <input type="checkbox" id="c-enabled" v-model="form.enabled" />
      <label for="c-enabled" style="margin:0">Enabled</label>
    </div>
    <template #footer>
      <button class="btn" @click="showModal = false">Cancel</button>
      <button class="btn btn-primary" @click="save">Save</button>
    </template>
  </Modal>
</template>
