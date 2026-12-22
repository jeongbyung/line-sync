<script setup>
import { EMPTY } from '../assets'

defineProps({
  kind: { type: String, default: 'events' },   // events | supply | review
  text: { type: String, required: true },
})
</script>

<template>
  <div class="empty-state">
    <img :src="EMPTY[kind]" alt="" />
    <p>{{ text }}</p>
  </div>
</template>

<style scoped>
.empty-state { display: grid; justify-items: center; gap: 6px; padding: 20px 12px 8px; color: var(--muted); font-size: 14px; }
.empty-state img { width: 150px; max-width: 60%; }
.empty-state p { margin: 0; }
</style>
