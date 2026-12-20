<script setup>
const props = defineProps({ risk: String })
const LABEL = { danger: '위험', warn: '주의', ok: '정상', done: '완료' }
</script>

<template>
  <span class="badge" :class="props.risk">{{ LABEL[props.risk] || props.risk }}</span>
</template>
