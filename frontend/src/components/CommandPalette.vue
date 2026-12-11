<script setup>
// Ctrl+K / Cmd+K jump-to-page palette.
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import Icon from './Icon.vue'

const props = defineProps({ open: Boolean, items: { type: Array, default: () => [] } })
const emit = defineEmits(['close'])
const router = useRouter()
const q = ref('')
const idx = ref(0)
const input = ref(null)

const results = computed(() => {
  const t = q.value.trim().toLowerCase()
  if (!t) return props.items
  return props.items.filter((i) => (i.section + ' ' + i.label).toLowerCase().includes(t))
})
watch(q, () => { idx.value = 0 })
watch(() => props.open, async (o) => {
  if (!o) return
  q.value = ''; idx.value = 0
  await nextTick()
  input.value?.focus()
})

function go(item) {
  if (!item) return
  emit('close')
  router.push(item.to)
}
function onKey(e) {
  if (e.key === 'Escape') { e.preventDefault(); emit('close') }
  else if (e.key === 'ArrowDown') { e.preventDefault(); idx.value = Math.min(idx.value + 1, results.value.length - 1) }
  else if (e.key === 'ArrowUp') { e.preventDefault(); idx.value = Math.max(idx.value - 1, 0) }
  else if (e.key === 'Enter') { e.preventDefault(); go(results.value[idx.value]) }
}
</script>

<template>
  <div v-if="open" class="palette-overlay" @mousedown.self="emit('close')">
    <div class="palette" role="dialog" aria-modal="true" aria-label="Go to page" @keydown="onKey">
      <div class="palette-input">
        <Icon name="search" :size="18" />
        <input ref="input" v-model="q" type="text" placeholder="Go to a page…" aria-label="Search pages" autocomplete="off" />
        <kbd>Esc</kbd>
      </div>
      <ul class="palette-list" role="listbox">
        <li v-for="(r, i) in results" :key="r.to" role="option" :aria-selected="i === idx"
            :class="{ on: i === idx }" @mousemove="idx = i" @click="go(r)">
          <span class="palette-label">{{ r.label }}</span>
          <span class="palette-section">{{ r.section }}</span>
        </li>
        <li v-if="!results.length" class="palette-empty">No page matches “{{ q }}”.</li>
      </ul>
    </div>
  </div>
</template>
