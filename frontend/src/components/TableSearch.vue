<script setup>
// Search box above a table; hidden while the list is still short.
defineProps({ modelValue: String, total: Number, placeholder: { type: String, default: 'Search' } })
defineEmits(['update:modelValue'])
</script>

<template>
  <input v-if="total > 8 || modelValue" type="search" class="table-search" :value="modelValue" :placeholder="placeholder"
    :aria-label="placeholder" @input="$emit('update:modelValue', $event.target.value)" />
</template>
