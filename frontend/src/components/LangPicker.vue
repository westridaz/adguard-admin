<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { LANGS, lang, setLang, t } from '../i18n'

// `up` opens the list above the button, for a picker at the bottom of a page.
defineProps({ up: { type: Boolean, default: false } })
const open = ref(false)
const box = ref(null)
const current = () => LANGS.find((l) => l.code === lang.value) || LANGS[0]
function choose(code) { setLang(code); open.value = false }
function onDoc(e) { if (open.value && box.value && !box.value.contains(e.target)) open.value = false }
function onKey(e) { if (e.key === 'Escape') open.value = false }
onMounted(() => document.addEventListener('click', onDoc))
onBeforeUnmount(() => document.removeEventListener('click', onDoc))
</script>

<template>
  <div ref="box" class="lang-picker" @keydown="onKey">
    <button type="button" class="lang-btn" aria-haspopup="listbox" :aria-expanded="open"
            :title="t('Language')" :aria-label="t('Language') + ': ' + current().name" @click="open = !open">
      {{ current().short }}
    </button>
    <ul v-if="open" class="lang-menu" :class="{ up }" role="listbox" :aria-label="t('Language')">
      <li v-for="l in LANGS" :key="l.code" role="option" :aria-selected="l.code === lang">
        <button type="button" class="lang-item" :class="{ on: l.code === lang }" @click="choose(l.code)">
          <span class="lang-short">{{ l.short }}</span><span>{{ l.name }}</span>
        </button>
      </li>
    </ul>
  </div>
</template>
