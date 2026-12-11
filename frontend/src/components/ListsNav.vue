<script setup>
const pages = [
  { to: '/lists/blocklists', label: 'Blocklists' },
  { to: '/lists/allowlists', label: 'Allowlists' },
  { to: '/lists/sources', label: 'Sources' },
  { to: '/lists/domains', label: 'Domains' },
]
</script>

<template>
  <div class="content" style="padding-bottom: 0">
    <nav class="segmented lists-nav" aria-label="Lists">
      <router-link v-for="p in pages" :key="p.to" :to="p.to" class="seg" active-class="on">{{ p.label }}</router-link>
    </nav>
  </div>
</template>
