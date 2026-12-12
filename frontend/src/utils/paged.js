import { ref, computed, watch } from 'vue'

// Search + paging over an array that is already in memory.
// `text(item)` returns the string the search looks in.
export function usePaged(items, text, size = 25) {
  const query = ref('')
  const page = ref(0)
  const filtered = computed(() => {
    const q = query.value.trim().toLowerCase()
    return q ? items.value.filter((i) => text(i).toLowerCase().includes(q)) : items.value
  })
  const pages = computed(() => Math.max(1, Math.ceil(filtered.value.length / size)))
  const shown = computed(() => filtered.value.slice(page.value * size, page.value * size + size))
  watch(query, () => { page.value = 0 })
  watch(pages, (n) => { if (page.value > n - 1) page.value = n - 1 })
  return { query, page, size, filtered, pages, shown }
}
