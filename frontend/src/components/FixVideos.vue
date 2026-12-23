<script setup>
// AMR 고장 조치 영상. YouTube Data API(F1302)로 AMR 제조사의 점검·조치 영상을 찾고, 누르면 화면 안에서 재생한다.
import { ref, watch } from 'vue'
import api, { errorText } from '../api'

const TOPICS = [['wheel', '바퀴가 돌지 않음'], ['sensor', '앞을 인식하지 못함'], ['power', '전원이 켜지지 않음'], ['all', '전체 점검']]
const props = defineProps({ code: String })
const topic = ref('')
const videos = ref([])
const notice = ref('')
const playing = ref(null)

async function pick(t) {
  topic.value = t
  playing.value = null
  notice.value = ''
  try {
    const { data } = await api.get('/videos/', { params: { topic: t } })
    if (topic.value !== t) return
    videos.value = data.videos
    if (!data.videos.length) notice.value = '검색된 영상이 없습니다.'
  } catch (e) {
    if (topic.value !== t) return
    videos.value = []
    notice.value = errorText(e)
  }
}
// 구동부 이상이면 바퀴, 경로 이탈이면 센서와 카메라 쪽 영상을 먼저 보여 준다
watch(() => props.code, (c) => pick(c === 'path' ? 'sensor' : 'wheel'), { immediate: true })
</script>

<template>
  <section class="panel mb-3">
    <div class="head">
      <div><h2>AMR 고장 조치 영상</h2><div class="sub">고장 증상에 맞는 점검·조치 영상을 YouTube에서 찾습니다. AMR 제조사 MiR의 공식 영상이라 기종에 따라 순서가 다를 수 있습니다.</div></div>
      <div class="btn-group" role="group" aria-label="고장 증상">
        <button v-for="[k, t] in TOPICS" :key="k" class="btn btn-sm" :class="topic === k ? 'btn-primary' : 'btn-outline-secondary'" :aria-pressed="topic === k" @click="pick(k)">{{ t }}</button>
      </div>
    </div>
    <p v-if="notice" class="notice">{{ notice }}</p>
    <template v-else>
      <div v-if="playing" class="player">
        <iframe :src="`https://www.youtube-nocookie.com/embed/${playing.video_id}?autoplay=1`" :title="playing.title" allow="autoplay; encrypted-media; fullscreen" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>
        <div class="btn-row"><b>{{ playing.title }}</b><button class="btn btn-sm btn-outline-secondary" @click="playing = null">닫기</button></div>
      </div>
      <div class="videos">
        <button v-for="v in videos" :key="v.video_id" type="button" class="video" :class="{ on: playing?.video_id === v.video_id }" @click="playing = v">
          <img :src="v.thumbnail" alt="" />
          <div><b>{{ v.title }}</b><div class="sub">{{ v.channel }}</div></div>
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
.head h2 { margin-bottom: 2px; }
.video { text-align: left; padding: 0; color: inherit; }
.video .sub { padding: 2px 0 0; }
.video.on { border-color: var(--accent); }
.player { max-width: 860px; margin-bottom: 14px; }
.player iframe { width: 100%; aspect-ratio: 16/9; border: 0; border-radius: 8px; display: block; margin-bottom: 8px; background: #000; }
.player .btn-row { justify-content: space-between; align-items: center; }
</style>
