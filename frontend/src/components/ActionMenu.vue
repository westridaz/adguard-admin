<script setup>
import { ref, nextTick, onMounted, onUnmounted } from 'vue'

const open = ref(false)
const root = ref(null)
const menuStyle = ref({})
const menuEl = ref(null)

function toggle() {
  open.value = !open.value
  if (open.value && root.value) {
    // Fixed positioning so the menu escapes scrollable/overflow containers.
    const r = root.value.getBoundingClientRect()
    const right = `${window.innerWidth - r.right}px`
    menuStyle.value = { position: 'fixed', top: `${r.bottom + 4}px`, right, maxHeight: `${window.innerHeight - r.bottom - 12}px`, overflowY: 'auto' }
    // A tall menu near the bottom of the window opens upward, or is capped
    // and scrolls, instead of running off the screen.
    nextTick(() => {
      const h = menuEl.value ? menuEl.value.scrollHeight : 0
      const below = window.innerHeight - r.bottom - 12
      const above = r.top - 12
      if (h > below && above > below) {
        menuStyle.value = { position: 'fixed', top: 'auto', bottom: `${window.innerHeight - r.top + 4}px`, right, maxHeight: `${above}px`, overflowY: 'auto' }
      }
    })
  }
}
function close() { open.value = false }
function onDocClick(e) {
  if (root.value && !root.value.contains(e.target)) open.value = false
}
function onScroll(e) {
  // Scrolling inside the menu itself must not close it.
  if (open.value && !(menuEl.value && e && e.target instanceof Node && menuEl.value.contains(e.target))) open.value = false
}

onMounted(() => {
  document.addEventListener('click', onDocClick)
  window.addEventListener('scroll', onScroll, true)
  window.addEventListener('resize', onScroll)
})
onUnmounted(() => {
  document.removeEventListener('click', onDocClick)
  window.removeEventListener('scroll', onScroll, true)
  window.removeEventListener('resize', onScroll)
})
</script>

<template>
  <div class="action-menu" ref="root">
    <button class="btn btn-sm btn-icon" :aria-expanded="open" title="Actions" @click="toggle">⋯</button>
    <!-- close after an item's own handler runs (events bubble up to here) -->
    <div v-if="open" ref="menuEl" class="menu" :style="menuStyle" @click="close">
      <slot />
    </div>
  </div>
</template>
