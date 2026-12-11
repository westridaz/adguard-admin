<script setup>
// A slide-in panel from the right. Every add/edit form and detail view in the
// app opens in one, so the page behind stays in view. `size="lg"` widens it for
// logs and long tables.
import { onBeforeUnmount, onMounted, ref } from 'vue'
import Icon from './Icon.vue'

defineProps({ title: String, size: { type: String, default: 'md' } })
const emit = defineEmits(['close'])

const panel = ref(null)
let opener = null
let prevOverflow = ''

function focusables() {
  return [...panel.value.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')]
    .filter((el) => el.offsetParent !== null)
}
function onKey(e) {
  if (e.key === 'Escape') {
    e.stopPropagation()
    emit('close')
  } else if (e.key === 'Tab' && panel.value) {
    // Keep keyboard focus inside the open panel.
    const items = focusables()
    if (!items.length) { e.preventDefault(); return }
    const first = items[0]
    const last = items[items.length - 1]
    if (e.shiftKey && (document.activeElement === first || document.activeElement === panel.value)) { e.preventDefault(); last.focus() }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
  }
}
onMounted(() => {
  opener = document.activeElement
  prevOverflow = document.body.style.overflow
  document.body.style.overflow = 'hidden'
  document.addEventListener('keydown', onKey)
  panel.value?.focus()
})
onBeforeUnmount(() => {
  document.removeEventListener('keydown', onKey)
  document.body.style.overflow = prevOverflow
  if (opener && opener.focus) opener.focus()
})
</script>

<template>
  <div class="drawer-overlay" @click.self="emit('close')">
    <aside ref="panel" class="drawer" :class="size" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1">
      <header class="drawer-header">
        <h2>{{ title }}</h2>
        <button class="btn btn-sm btn-icon btn-ghost" type="button" aria-label="Close" @click="emit('close')">
          <Icon name="x" :size="16" />
        </button>
      </header>
      <div class="drawer-body"><slot /></div>
      <footer v-if="$slots.footer" class="drawer-footer"><slot name="footer" /></footer>
    </aside>
  </div>
</template>
