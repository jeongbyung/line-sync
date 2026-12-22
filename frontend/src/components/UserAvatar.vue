<script setup>
import { computed } from 'vue'
import { avatarUrl } from '../assets'

const props = defineProps({
  username: { type: String, default: '' },
  name: { type: String, default: '' },
  size: { type: Number, default: 32 },
})
const src = computed(() => avatarUrl(props.username))
const initial = computed(() => (props.name || props.username || '?').trim().charAt(0).toUpperCase())
</script>

<template>
  <img v-if="src" :src="src" :alt="name || username" class="avatar" :style="{ width: `${size}px`, height: `${size}px` }" />
  <span v-else class="avatar initial" :style="{ width: `${size}px`, height: `${size}px`, fontSize: `${Math.round(size * 0.42)}px` }">{{ initial }}</span>
</template>

<style scoped>
.avatar { border-radius: 50%; flex: none; vertical-align: middle; }
.initial { display: inline-grid; place-items: center; background: #e3edf9; color: #1f4f8f; font-weight: 700; }
</style>
