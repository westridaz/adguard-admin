<script setup>
import { themePref, setThemePref } from '../theme'
import Icon from './Icon.vue'
const options = [
  { value: 'system', icon: 'monitor', label: 'Follow system theme' },
  { value: 'light', icon: 'sun', label: 'Light theme' },
  { value: 'dark', icon: 'moon', label: 'Dark theme' },
]
</script>

<template>
  <div class="seg" role="group" aria-label="Theme">
    <button v-for="o in options" :key="o.value" type="button" class="seg-btn"
            :class="{ on: themePref === o.value }" :aria-pressed="themePref === o.value"
            :title="o.label" :aria-label="o.label" @click="setThemePref(o.value)">
      <Icon :name="o.icon" :size="16" />
    </button>
  </div>
</template>
