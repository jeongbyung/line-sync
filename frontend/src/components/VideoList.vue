<script setup>
// YouTube Data API(F1302) 영상 추천. 키가 없으면 서버가 503과 안내 문구를 준다.
import { ref, watch } from 'vue'
import api, { errorText } from '../api'

const props = defineProps({ defectClass: String, q: String, title: { type: String, default: '작업 표준·교육 영상' } })
const videos = ref([])
const notice = ref('')
const query = ref('')

async function load() {
  notice.value = ''
  try {
    const { data } = await api.get('/videos/', { params: { defect_class: props.defectClass, q: props.q } })
    videos.value = data.videos
    query.value = data.query
    if (!data.videos.length) notice.value = '검색된 영상이 없습니다.'
  } catch (e) {
    videos.value = []
    query.value = e.response?.data?.query || ''
    notice.value = errorText(e)
  }
}
watch(() => [props.defectClass, props.q], load, { immediate: true })
</script>

<template>
  <div>
    <h3>{{ title }} <span class="sub">YouTube 검색어: {{ query }}</span></h3>
    <p v-if="notice" class="notice">{{ notice }}</p>
    <div v-else class="videos">
      <a v-for="v in videos" :key="v.video_id" :href="v.url" target="_blank" rel="noopener" class="video">
        <img :src="v.thumbnail" :alt="v.title" />
        <div><b>{{ v.title }}</b><div class="sub">{{ v.channel }}</div></div>
      </a>
    </div>
  </div>
</template>
