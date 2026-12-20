<script setup>
const props = defineProps({ page: Number, pages: Number, count: Number })
const emit = defineEmits(['go'])
</script>

<template>
  <div class="pager">
    <span>총 {{ props.count.toLocaleString() }}건 · {{ props.page }} / {{ props.pages }} 페이지</span>
    <button class="btn btn-sm btn-outline-secondary" :disabled="props.page <= 1" @click="emit('go', props.page - 1)">이전</button>
    <button class="btn btn-sm btn-outline-secondary" :disabled="props.page >= props.pages" @click="emit('go', props.page + 1)">다음</button>
  </div>
</template>
