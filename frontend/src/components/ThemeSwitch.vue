<script setup>
import { themePref, setThemePref } from '../theme'
import Icon from './Icon.vue'
import { t } from '../i18n'
const options = [
  { value: 'system', icon: 'monitor', label: 'Follow system theme' },
  { value: 'light', icon: 'sun', label: 'Light theme' },
  { value: 'dark', icon: 'moon', label: 'Dark theme' },
]
</script>

<template>
  <div class="seg" role="group" :aria-label="t('Theme')">
    <button v-for="o in options" :key="o.value" type="button" class="seg-btn"
            :class="{ on: themePref === o.value }" :aria-pressed="themePref === o.value"
            :title="t(o.label)" :aria-label="t(o.label)" @click="setThemePref(o.value)">
      <Icon :name="o.icon" :size="16" />
    </button>
  </div>
</template>
