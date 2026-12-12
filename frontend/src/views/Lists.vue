<script setup>
import { copyText } from '../utils/clipboard'
import ListsNav from '../components/ListsNav.vue'
import TableSearch from '../components/TableSearch.vue'
import TablePager from '../components/TablePager.vue'
import { usePaged } from '../utils/paged'
// Blocklists / Allowlists: the lists this app builds from its sources, and
// where each one applies (all servers, some zones, or one server).
import { ref, computed, onMounted, watch } from 'vue'
import api from '../api'
import { useAuth } from '../stores/auth'
import Modal from '../components/Modal.vue'
import ZonePicker from '../components/ZonePicker.vue'
import ZoneBadge from '../components/ZoneBadge.vue'

const props = defineProps({ kind: { type: String, default: 'blocklist' } })
const auth = useAuth()
const isAllow = computed(() => props.kind === 'allowlist')
const noun = computed(() => (isAllow.value ? 'allowlist' : 'blocklist'))

const lists = ref([])
const sources = ref([])
const paged = usePaged(lists, (l) => `${l.name} ${l.description || ''} ${l.slug} ${l.source_ids.map((id) => sourceById(id)?.name || '').join(' ')}`)
const zones = ref([])
const servers = ref([])
const local = ref([])
const error = ref('')
const loading = ref(true)

const zoneName = (id) => zones.value.find((z) => z.id === id)?.name || `#${id}`
const serverName = (id) => servers.value.find((s) => s.id === id)?.name || '—'
const num = (n) => (n == null ? '—' : Number(n).toLocaleString())
const sourcesOfKind = computed(() => sources.value.filter((s) => s.role === props.kind))
const sourceQuery = ref('')
const shownSources = computed(() => {
  const q = sourceQuery.value.trim().toLowerCase()
  return q ? sourcesOfKind.value.filter((s) => s.name.toLowerCase().includes(q)) : sourcesOfKind.value
})
const sourceById = (id) => sources.value.find((s) => s.id === id)

async function load() {
  try {
    const [l, s, z, v, e] = await Promise.all([
      api.get('/lists', { params: { kind: props.kind } }), api.get('/lists/sources'),
      api.get('/zones'), api.get('/servers'), api.get('/lists/local', { params: { kind: props.kind } }),
    ])
    lists.value = l.data; sources.value = s.data; zones.value = z.data; servers.value = v.data; local.value = e.data
    error.value = ''
  } catch (e) { error.value = e.response?.data?.detail || 'Could not load lists' } finally { loading.value = false }
}
onMounted(load)
watch(() => props.kind, () => { loading.value = true; load() })

// ---- where it applies ----
const where = (l) => (!l.enabled ? 'off' : l.scope === 'global' ? 'global' : l.scope)

// ---- edit / create drawer ----
const show = ref(false)
const editing = ref(null)
const form = ref({})
const formError = ref('')
const saving = ref(false)
const copied = ref(false)

function open(l) {
  editing.value = l
  sourceQuery.value = ''
  copied.value = false
  formError.value = ''
  form.value = l
    ? { name: l.name, slug: l.slug, description: l.description, source_ids: [...l.source_ids], include_local: l.include_local,
        where: where(l), zone_ids: [...(l.zone_ids || [])], server_id: l.server_id, show_on_login: !!l.show_on_login }
    : { name: '', slug: '', description: '', source_ids: [], include_local: isAllow.value, where: 'off', zone_ids: [], server_id: null, show_on_login: false }
  show.value = true
}
function toggleSource(id) {
  const set = new Set(form.value.source_ids)
  set.has(id) ? set.delete(id) : set.add(id)
  form.value.source_ids = [...set]
}
function body() {
  const w = form.value.where
  return {
    name: form.value.name, description: form.value.description, source_ids: form.value.source_ids,
    include_local: form.value.include_local,
    show_on_login: !!form.value.show_on_login,
    enabled: w !== 'off',
    scope: w === 'zone' ? 'zone' : w === 'server' ? 'server' : 'global',
    zone_ids: w === 'zone' ? form.value.zone_ids : [],
    server_id: w === 'server' ? form.value.server_id : null,
  }
}
async function save() {
  formError.value = ''
  if (form.value.where === 'zone' && !form.value.zone_ids.length) { formError.value = 'Pick at least one zone.'; return }
  if (form.value.where === 'server' && !form.value.server_id) { formError.value = 'Pick a server.'; return }
  saving.value = true
  try {
    if (editing.value) {
      const b = body()
      if (form.value.slug.trim() && form.value.slug.trim() !== editing.value.slug) b.slug = form.value.slug.trim()
      await api.patch(`/lists/${editing.value.id}`, b)
    }
    else await api.post('/lists', { ...body(), kind: props.kind, slug: form.value.slug.trim() || null })
    show.value = false
    await load()
  } catch (e) { formError.value = e.response?.data?.detail || 'Save failed' } finally { saving.value = false }
}
async function remove(l) {
  if (!confirm(`Delete ${noun.value} "${l.name}"? Servers stop using it.`)) return
  try { await api.delete(`/lists/${l.id}`); show.value = false; await load() }
  catch (e) { error.value = e.response?.data?.detail || 'Delete failed' }
}
async function toggle(l) {
  try { await api.patch(`/lists/${l.id}`, { enabled: !l.enabled }); await load() }
  catch (e) { error.value = e.response?.data?.detail || 'Could not change the list' }
}
const copiedId = ref(null)
async function copyRow(l) {
  try { await copyText(l.url); copiedId.value = l.id; setTimeout(() => { copiedId.value = null }, 1500) } catch { /* clipboard blocked */ }
}
async function copyUrl(url) {
  try { await copyText(url); copied.value = true; setTimeout(() => { copied.value = false }, 1500) } catch { /* clipboard blocked */ }
}

// ---- own domains ----
const newDomain = ref('')
const newNote = ref('')
const localError = ref('')
async function addLocal() {
  localError.value = ''
  if (!newDomain.value.trim()) return
  try {
    await api.post('/lists/local', { kind: props.kind, domain: newDomain.value, note: newNote.value })
    newDomain.value = ''; newNote.value = ''
    await load()
  } catch (e) { localError.value = e.response?.data?.detail || 'Could not add the domain' }
}
async function delLocal(e) { await api.delete(`/lists/local/${e.id}`); await load() }
</script>

<template>
  <ListsNav />
  <div class="topbar">
    <h1>{{ isAllow ? 'Allowlists' : 'Blocklists' }}</h1>
    <button v-if="auth.isEditor" class="btn btn-primary" @click="open(null)">+ New {{ noun }}</button>
  </div>
  <div class="content">
    <div v-if="error" class="alert alert-error" @click="error = ''">{{ error }}</div>
    <p class="muted" style="margin-top:0">
      {{ isAllow
        ? 'Allowlists exempt domains from blocking.'
        : 'Blocklists are built from the sources on the Sources tab.' }}
      Choose where each one applies: every server, some zones, or one server. Switching a list on adds it
      to those servers on the next sync.
    </p>

    <div class="card" style="margin-bottom:24px">
      <table class="stack">
        <thead><tr><th>List</th><th>Sources</th><th>Domains</th><th>Applies to</th><th></th></tr></thead>
        <tbody>
          <tr v-for="l in paged.shown.value" :key="l.id">
            <td class="c-host" data-label="List">
              <strong>{{ l.name }}</strong>
              <div v-if="l.description" class="muted">{{ l.description }}</div>
              <div class="list-url">
                <span class="mono" :title="l.url">{{ l.url }}</span>
                <button class="btn btn-sm" type="button" @click="copyRow(l)">{{ copiedId === l.id ? 'Copied' : 'Copy address' }}</button>
              </div>
            </td>
            <td data-label="Sources">
              <div class="badges">
                <span v-for="id in l.source_ids" :key="id" class="chip" :class="{ off: !sourceById(id)?.enabled }"
                      :title="sourceById(id)?.enabled ? '' : 'This source is switched off'">{{ sourceById(id)?.name || '—' }}</span>
                <span v-if="l.include_local" class="chip mine">my domains</span>
                <span v-if="!l.source_ids.length && !l.include_local" class="muted">none</span>
              </div>
            </td>
            <td data-label="Domains">{{ num(l.domains) }}</td>
            <td data-label="Applies to">
              <span v-if="!l.enabled" class="muted">Not used</span>
              <span v-else-if="l.scope === 'global'">All servers</span>
              <span v-else-if="l.scope === 'server'">{{ serverName(l.server_id) }}</span>
              <span v-else class="zone-pills"><ZoneBadge v-for="id in l.zone_ids" :key="id" :id="id" :label="zoneName(id)" /></span>
            </td>
            <td class="row-actions">
              <button v-if="auth.isEditor" class="badge" :class="l.enabled ? 'synced' : 'offline'" style="cursor:pointer;border:none"
                      :title="l.enabled ? 'Stop using this list' : 'Use this list on all servers'" @click="toggle(l)">{{ l.enabled ? 'on' : 'off' }}</button>
              <button class="btn btn-sm" @click="open(l)">{{ auth.isEditor ? 'Edit' : 'View' }}</button>
            </td>
          </tr>
          <tr v-if="lists.length && !paged.filtered.value.length"><td colspan="6" class="empty">Nothing matches “{{ paged.query.value }}”.</td></tr>
          <tr v-if="!lists.length && !loading"><td colspan="5" class="empty">
            No {{ noun }}s yet. {{ sources.length ? `Create one and choose which sources it is built from.` : 'Add a source on the Sources tab first, then create a list from it.' }}
          </td></tr>
        </tbody>
      </table>
    </div>
    <TablePager v-model:page="paged.page.value" :pages="paged.pages.value" :total="paged.filtered.value.length" :size="paged.size" />

    <div class="card">
      <div class="card-header">
        <h2>{{ isAllow ? 'Domains I always allow' : 'Domains I always block' }}</h2>
        <span class="muted">Added to every {{ noun }} that includes “my domains”.</span>
      </div>
      <div class="card-body">
        <div v-if="localError" class="alert alert-error">{{ localError }}</div>
        <form v-if="auth.isEditor" class="flex" style="gap:8px;margin-bottom:14px;flex-wrap:wrap" @submit.prevent="addLocal">
          <input v-model="newDomain" placeholder="example.com" style="flex:1 1 220px" aria-label="Domain" />
          <input v-model="newNote" placeholder="Note (optional)" style="flex:1 1 220px" aria-label="Note" />
          <button class="btn btn-primary" type="submit">Add</button>
        </form>
        <table v-if="local.length">
          <thead><tr><th>Domain</th><th>Note</th><th></th></tr></thead>
          <tbody>
            <tr v-for="e in local" :key="e.id">
              <td class="mono">{{ e.domain }}</td><td class="muted">{{ e.note || '—' }}</td>
              <td class="row-actions"><button v-if="auth.isEditor" class="btn btn-sm btn-danger" @click="delLocal(e)">Remove</button></td>
            </tr>
          </tbody>
        </table>
        <p v-else class="muted" style="margin:0">Nothing added yet.</p>
      </div>
    </div>
  </div>

  <Modal v-if="show" :title="editing ? editing.name : `New ${noun}`" @close="show = false">
    <div v-if="formError" class="alert alert-error">{{ formError }}</div>
    <div class="form-row"><label>Name</label><input v-model="form.name" :disabled="!auth.isEditor" /></div>
    <div class="form-row"><label>Description</label><input v-model="form.description" placeholder="Optional" :disabled="!auth.isEditor" /></div>
    <div class="form-row"><label>{{ editing ? 'Address name' : 'Address name (optional)' }}</label>
      <input v-model="form.slug" :placeholder="editing ? '' : 'made from the name'" class="mono" :disabled="!auth.isEditor" />
      <div class="hint">The list is served at /lists/&lt;this&gt;.txt. Left empty, it is made from the name.
        <template v-if="editing">If you change it, servers get the new address on the next sync and the old address stops working.</template>
        <template v-else>Use the old name, for example fraude-all, to keep an address your servers already use.</template></div></div>

    <div class="form-row">
      <label>Where it applies</label>
      <div class="segmented" role="radiogroup" aria-label="Where it applies">
        <button v-for="o in [['off', 'Not used'], ['global', 'All servers'], ['zone', 'Zones'], ['server', 'One server']]" :key="o[0]"
                type="button" role="radio" :aria-checked="form.where === o[0]" :class="{ on: form.where === o[0] }"
                :disabled="!auth.isEditor" @click="form.where = o[0]">{{ o[1] }}</button>
      </div>
    </div>
    <div class="form-row" v-if="form.where === 'zone'">
      <label>Zones</label>
      <ZonePicker v-model="form.zone_ids" :zones="zones" />
    </div>
    <div class="form-row" v-if="form.where === 'server'">
      <label>Server</label>
      <select v-model="form.server_id" :disabled="!auth.isEditor">
        <option :value="null" disabled>Select a server…</option>
        <option v-for="s in servers" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
    </div>

    <div class="form-row checkbox-row">
      <input type="checkbox" id="show-login" v-model="form.show_on_login" :disabled="!auth.isEditor" />
      <label for="show-login" style="margin:0">Show on the sign-in page, so anyone who can open this app can copy its address</label>
    </div>

    <div class="form-row">
      <label>Built from</label>
      <input v-if="sourcesOfKind.length > 5" v-model="sourceQuery" type="search" placeholder="Search sources" style="margin-bottom:8px" />
      <div class="hint" style="margin:0 0 6px">{{ form.source_ids.length }} selected<template v-if="sourceQuery.trim()"> · showing {{ shownSources.length }} of {{ sourcesOfKind.length }}</template></div>
      <div class="source-pick">
        <label v-for="s in shownSources" :key="s.id" class="zone-opt">
          <input type="checkbox" :checked="form.source_ids.includes(s.id)" :disabled="!auth.isEditor" @change="toggleSource(s.id)" />
          <span class="source-name">{{ s.name }}</span>
          <span class="muted">{{ s.enabled ? `${num(s.domain_count)} domains` : 'off' }}</span>
        </label>
        <div v-if="sourcesOfKind.length && !shownSources.length" class="hint" style="padding:6px">No source matches.</div>
        <div v-if="!sourcesOfKind.length" class="hint" style="padding:6px">No {{ noun }} sources yet. Add one on the Sources tab.</div>
      </div>
    </div>
    <div class="form-row checkbox-row">
      <input type="checkbox" id="l-local" v-model="form.include_local" :disabled="!auth.isEditor" />
      <label for="l-local" style="margin:0">Include my own domains</label>
    </div>

    <p v-if="!editing" class="hint" style="margin-top:0">The address servers fetch appears in the list as soon as you save.</p>
    <div v-if="editing" class="form-row">
      <label>Address servers fetch</label>
      <div class="flex" style="gap:8px">
        <input :value="editing.url" readonly class="mono" style="flex:1;font-size:12px" @focus="$event.target.select()" />
        <button class="btn btn-sm" type="button" @click="copyUrl(editing.url)">{{ copied ? 'Copied' : 'Copy' }}</button>
      </div>
      <div class="hint">Anyone who can reach this app can read the list. It contains domains only.</div>
    </div>
    <template #footer>
      <button v-if="editing && auth.isEditor" class="btn btn-danger" style="margin-right:auto" @click="remove(editing)">Delete</button>
      <button class="btn" @click="show = false">{{ auth.isEditor ? 'Cancel' : 'Close' }}</button>
      <button v-if="auth.isEditor" class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? 'Saving…' : 'Save' }}</button>
    </template>
  </Modal>
</template>
