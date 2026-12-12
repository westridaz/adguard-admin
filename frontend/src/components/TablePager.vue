<script setup>
// Previous / next under a table; hidden when everything fits on one page.
defineProps({ page: Number, pages: Number, total: Number, size: Number })
defineEmits(['update:page'])
</script>

<template>
  <div v-if="pages > 1" class="pager">
    <button class="btn btn-sm" :disabled="page === 0" @click="$emit('update:page', page - 1)">Previous</button>
    <span class="muted">{{ page * size + 1 }}–{{ Math.min(total, page * size + size) }} of {{ total }}</span>
    <button class="btn btn-sm" :disabled="page >= pages - 1" @click="$emit('update:page', page + 1)">Next</button>
  </div>
</template>
